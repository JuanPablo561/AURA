"""Bioprinting Physics Engine — analytical power-law flow in a straight circular nozzle.

Closed-form solution of the momentum balance for a power-law fluid  tau = K * gdot^n  in
fully developed laminar pipe flow (Rabinowitsch-Mooney). For n = 1 it reduces exactly to
Hagen-Poiseuille. All quantities are SI.

Simplifications (always reported with the result): steady, incompressible, isothermal,
fully developed laminar flow, no wall slip, straight tube of constant radius, no entrance
or exit losses, no yield stress, no elasticity. Real bioink extrusion violates several of
these (wall slip, conical nozzles, entrance effects), so results are first-order estimates.
"""

import math

from pydantic import Field

from sis.contracts import SISModel

SIMPLIFICATIONS = [
    "steady, incompressible, isothermal flow",
    "fully developed laminar flow (no entrance/exit losses)",
    "no wall slip",
    "straight circular tube of constant radius",
    "power-law fluid without yield stress or elasticity",
]

# Conventional transition threshold for the Metzner-Reed Reynolds number.
LAMINAR_RE_LIMIT = 2100.0


class PipeFlowResult(SISModel):
    model: str = "power_law_pipe_flow_analytical"
    model_version: str = "0.1.0"
    mean_velocity: float = Field(description="m/s")
    wall_shear_rate: float = Field(description="1/s")
    wall_shear_stress: float = Field(description="Pa")
    pressure_drop: float = Field(description="Pa")
    reynolds_metzner_reed: float | None = Field(
        description="Generalised Reynolds number; None when density was not provided."
    )
    laminar_assumption_ok: bool | None
    simplifications: list[str]
    epistemic_class: str = "mathematical_result"
    validation_note: str = (
        "Exact solution of the stated idealised model; not validated against experiments."
    )


def power_law_pipe_flow(
    *,
    flow_rate: float,
    radius: float,
    length: float,
    consistency_k: float,
    flow_index_n: float,
    density: float | None = None,
) -> PipeFlowResult:
    for name, value in (
        ("flow_rate", flow_rate), ("radius", radius), ("length", length),
        ("consistency_k", consistency_k), ("flow_index_n", flow_index_n),
    ):
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a positive finite number")
    if density is not None and not (math.isfinite(density) and density > 0):
        raise ValueError("density must be a positive finite number")

    n, k = flow_index_n, consistency_k
    velocity = flow_rate / (math.pi * radius**2)
    rabinowitsch = (3.0 * n + 1.0) / (4.0 * n)
    wall_rate = rabinowitsch * 4.0 * flow_rate / (math.pi * radius**3)
    wall_stress = k * wall_rate**n
    pressure_drop = 2.0 * length * wall_stress / radius

    reynolds: float | None = None
    laminar: bool | None = None
    if density is not None:
        diameter = 2.0 * radius
        reynolds = (
            density * velocity ** (2.0 - n) * diameter**n
            / (k * 8.0 ** (n - 1.0) * rabinowitsch**n)
        )
        laminar = reynolds < LAMINAR_RE_LIMIT

    return PipeFlowResult(
        mean_velocity=velocity,
        wall_shear_rate=wall_rate,
        wall_shear_stress=wall_stress,
        pressure_drop=pressure_drop,
        reynolds_metzner_reed=reynolds,
        laminar_assumption_ok=laminar,
        simplifications=SIMPLIFICATIONS,
    )


def reynolds_number(density: float, velocity: float, length: float, viscosity: float) -> float:
    """Re = rho * v * L / mu (Newtonian, SI)."""
    if min(density, velocity, length, viscosity) <= 0:
        raise ValueError("all arguments must be positive")
    return density * velocity * length / viscosity


def peclet_number(velocity: float, length: float, diffusivity: float) -> float:
    """Pe = v * L / D (mass transfer, SI)."""
    if min(velocity, length, diffusivity) <= 0:
        raise ValueError("all arguments must be positive")
    return velocity * length / diffusivity
