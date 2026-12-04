"""Analytical and conservation checks for the insulated-slab solver."""

import numpy as np
import pytest

from sis.contracts import Quantity
from sis.engines.simulation.heat_diffusion import HeatDiffusionRequest, solve


def request_for(temperature: list[float]) -> HeatDiffusionRequest:
    return HeatDiffusionRequest(
        length=Quantity(value=1, unit="m"),
        diffusivity=Quantity(value=0.1, unit="m^2/s"),
        duration=Quantity(value=1, unit="s"),
        initial_temperature=temperature,
    )


def test_insulated_diffusion_conserves_energy_and_does_not_create_extrema() -> None:
    initial = [280.0, 310.0, 300.0, 302.0, 325.0, 303.0, 299.0]
    result = solve(request_for(initial))
    temperature = np.asarray(result.temperature_k)

    np.testing.assert_array_equal(temperature[0], initial)
    np.testing.assert_allclose(temperature.mean(axis=1), np.mean(initial), atol=1e-10, rtol=0)
    assert temperature.min() >= min(initial) - 1e-10
    assert temperature.max() <= max(initial) + 1e-10
    assert temperature[-1].std() < temperature[0].std()
    assert result.conservation_check.passed
    assert not result.physically_validated


def test_cosine_mode_converges_to_analytical_solution_as_grid_is_refined() -> None:
    errors = []
    for cells in (16, 32, 64):
        centres = (np.arange(cells) + 0.5) / cells
        # Average the exact mode over each finite-volume cell.
        initial_mode = 20 * np.cos(np.pi * centres) * np.sinc(1 / (2 * cells))
        expected = 300 + initial_mode * np.exp(-0.1 * np.pi**2)
        result = solve(request_for((300 + initial_mode).tolist()))

        np.testing.assert_allclose(result.cell_centres_m, centres, rtol=0, atol=1e-14)
        errors.append(float(np.max(np.abs(result.temperature_k[-1] - expected))))

    assert errors[-1] < 0.002
    assert errors[0] / errors[1] == pytest.approx(4, rel=0.02)
    assert errors[1] / errors[2] == pytest.approx(4, rel=0.02)
