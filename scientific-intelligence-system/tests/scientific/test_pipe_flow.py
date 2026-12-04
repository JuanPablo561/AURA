"""Analytical benchmarks for power-law nozzle flow."""

import math

import pytest
from scipy.integrate import quad

from sis.engines.biofabrication.pipe_flow import (
    peclet_number,
    power_law_pipe_flow,
    reynolds_number,
)

Q, R, L = 2.0e-9, 2.05e-4, 1.27e-2  # m^3/s, m, m (illustrative nozzle, not measured data)


def test_newtonian_limit_is_hagen_poiseuille() -> None:
    mu, rho = 0.05, 1000.0
    result = power_law_pipe_flow(
        flow_rate=Q, radius=R, length=L, consistency_k=mu, flow_index_n=1.0, density=rho
    )
    assert result.pressure_drop == pytest.approx(8 * mu * L * Q / (math.pi * R**4), rel=1e-12)
    assert result.wall_shear_rate == pytest.approx(4 * Q / (math.pi * R**3), rel=1e-12)
    velocity = Q / (math.pi * R**2)
    assert result.reynolds_metzner_reed == pytest.approx(
        reynolds_number(rho, velocity, 2 * R, mu), rel=1e-12
    )
    assert result.laminar_assumption_ok is True


@pytest.mark.parametrize("n", [0.3, 0.5, 0.8, 1.0, 1.4])
def test_mass_conservation_velocity_profile_integrates_to_flow_rate(n: float) -> None:
    """Independent check: integrate the analytical velocity profile driven by the
    predicted pressure drop and recover the imposed volumetric flow rate."""
    k = 30.0
    result = power_law_pipe_flow(flow_rate=Q, radius=R, length=L, consistency_k=k, flow_index_n=n)
    gradient = result.pressure_drop / L
    exponent = (n + 1.0) / n

    def velocity(r: float) -> float:
        return (n / (n + 1.0)) * (gradient / (2.0 * k)) ** (1.0 / n) * (R**exponent - r**exponent)

    integrated, _ = quad(lambda r: 2.0 * math.pi * r * velocity(r), 0.0, R)
    assert integrated == pytest.approx(Q, rel=1e-8)


def test_shear_thinning_lowers_pressure_drop_at_high_wall_rate() -> None:
    newtonian = power_law_pipe_flow(
        flow_rate=Q, radius=R, length=L, consistency_k=30, flow_index_n=1
    )
    thinning = power_law_pipe_flow(
        flow_rate=Q, radius=R, length=L, consistency_k=30, flow_index_n=0.4
    )
    assert newtonian.wall_shear_rate > 1.0  # premise of the comparison
    assert thinning.pressure_drop < newtonian.pressure_drop


def test_reynolds_is_not_reported_without_density() -> None:
    result = power_law_pipe_flow(
        flow_rate=Q, radius=R, length=L, consistency_k=30, flow_index_n=0.5
    )
    assert result.reynolds_metzner_reed is None and result.laminar_assumption_ok is None
    assert len(result.simplifications) >= 5


def test_turbulent_regime_is_flagged() -> None:
    result = power_law_pipe_flow(
        flow_rate=1e-3, radius=5e-3, length=1.0, consistency_k=1e-3, flow_index_n=1.0, density=1000
    )
    assert result.laminar_assumption_ok is False


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_non_physical_inputs_are_rejected(bad: float) -> None:
    with pytest.raises(ValueError):
        power_law_pipe_flow(flow_rate=bad, radius=R, length=L, consistency_k=1, flow_index_n=1)


def test_peclet_number() -> None:
    assert peclet_number(1e-3, 1e-4, 1e-10) == pytest.approx(1000.0)
    with pytest.raises(ValueError):
        peclet_number(1e-3, 1e-4, 0.0)
