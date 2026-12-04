"""Transient 1D heat diffusion on a uniform, insulated slab."""

import math
from typing import Literal

import numpy as np
import scipy
from pydantic import Field, FiniteFloat
from scipy.fft import dct, idct

from sis import __version__
from sis.contracts import Quantity, SISModel
from sis.contracts.prediction import ConservationCheck
from sis.engines.mathematical.units import scalar_to_si, to_si

METHOD = "cell-centred finite volumes with cosine modes"
ENERGY_TOLERANCE = 1e-12


class HeatDiffusionInputError(ValueError):
    """The inputs cannot be represented within the supported simulation domain."""


class HeatDiffusionRequest(SISModel):
    length: Quantity
    diffusivity: Quantity
    duration: Quantity
    initial_temperature: list[FiniteFloat] = Field(
        min_length=4, max_length=512,
        description="Cell averages ordered from left to right on an evenly spaced grid.",
    )
    temperature_unit: Literal["K", "degC", "degF"] = "K"
    snapshots: int = Field(
        default=11, ge=2, le=101,
        description="Number of equally spaced outputs including start and end.",
    )


class HeatDiffusionResult(SISModel):
    method: str = METHOD
    equation: str = "dT/dt = alpha * d²T/dx²"
    boundary_condition: Literal["insulated"] = "insulated"
    diffusivity_m2_s: float
    cell_width_m: float
    cell_centres_m: list[float]
    times_s: list[float]
    temperature_k: list[list[float]]
    conservation_check: ConservationCheck
    software_versions: dict[str, str]
    physically_validated: Literal[False] = False
    limitations: list[str] = Field(default_factory=lambda: [
        "One-dimensional homogeneous slab with constant thermal properties.",
        "No heat sources, material changes or heat exchange with the surroundings.",
        "Spatial discretisation error depends on grid resolution and profile smoothness.",
        "No uncertainty estimate or comparison with experimental measurements.",
    ])


def _positive_si(quantity: Quantity, kind: str) -> float:
    value = scalar_to_si(quantity.value, quantity.unit, kind)
    if not math.isfinite(value) or value <= 0.0:
        raise HeatDiffusionInputError(f"{kind} must be finite and strictly positive")
    return value


def solve(request: HeatDiffusionRequest) -> HeatDiffusionResult:
    """Evolve the discrete Laplacian exactly in time for zero boundary flux."""
    length = _positive_si(request.length, "length")
    alpha = _positive_si(request.diffusivity, "diffusivity")
    duration = _positive_si(request.duration, "time")
    if length < 1e-12 or duration < 1e-12:
        raise HeatDiffusionInputError("length and duration must each be at least 1e-12 in SI")
    # Compute the dimensionless Fourier number without squaring extreme lengths.
    log_fourier = math.log(alpha) + math.log(duration) - 2.0 * math.log(length)
    if not math.log(1e-12) <= log_fourier <= math.log(1e6):
        raise HeatDiffusionInputError("alpha * duration / length² must be between 1e-12 and 1e6")

    initial = to_si(request.initial_temperature, request.temperature_unit, "temperature")
    if not np.isfinite(initial).all() or np.any(initial < 1e-6) or np.any(initial > 1e5):
        raise HeatDiffusionInputError(
            "absolute temperatures must be between 1e-6 K and 100000 K"
        )

    n = len(initial)
    cell_width = length / n
    fractions = np.linspace(0.0, 1.0, request.snapshots)
    indices = np.arange(n, dtype=np.float64)
    # For reflected cell averages, the kth eigenvalue of the negative Laplacian
    # times length² is 4*n²*sin²(k*pi/(2*n)).
    decay = 4.0 * n**2 * np.sin(np.pi * indices / (2 * n))**2 * math.exp(log_fourier)
    mean = float(initial.mean())
    modes = dct(initial - mean, norm="ortho")
    modes[0] = 0.0
    values = mean + idct(modes * np.exp(-fractions[:, None] * decay), norm="ortho", axis=1)
    values[0] = initial
    max_relative_error = float(np.max(np.abs(values.mean(axis=1) - mean)) / mean)

    return HeatDiffusionResult(
        diffusivity_m2_s=alpha,
        cell_width_m=cell_width,
        cell_centres_m=((indices + 0.5) * cell_width).tolist(),
        times_s=(fractions * duration).tolist(),
        temperature_k=values.tolist(),
        conservation_check=ConservationCheck(
            quantity="thermal energy (proportional to mean absolute temperature)",
            relative_error=max_relative_error,
            tolerance=ENERGY_TOLERANCE,
            passed=max_relative_error <= ENERGY_TOLERANCE,
        ),
        software_versions={"sis": __version__, "numpy": np.__version__, "scipy": scipy.__version__},
    )
