"""Rheology engine checks against known solutions.

All data here are SYNTHETIC, generated from known parameters with a fixed seed.
They test parameter recovery, not agreement with any real material.
"""

from typing import Any

import numpy as np
import pytest

from sis.engines.biofabrication.rheology import MODELS, RheologyInputError, compare_models

SEED = 20261203


def _params(comparison: Any, model: str) -> dict[str, float]:
    fit = next(f for f in comparison.fits if f.model == model)
    assert fit.fitted, fit.reason_not_fitted
    return {p.name: p.value for p in fit.parameters}


def test_power_law_exact_recovery_and_parsimony() -> None:
    gdot = np.logspace(-1, 3, 25)
    eta = MODELS["power_law"].viscosity(gdot, 12.5, 0.42)
    result = compare_models(gdot.tolist(), eta.tolist())
    params = _params(result, "power_law")
    assert params["K"] == pytest.approx(12.5, rel=1e-6)
    assert params["n"] == pytest.approx(0.42, rel=1e-6)
    # Richer models reproduce the same curve; the simplest adequate one must win.
    assert result.best_model == "power_law"
    assert "shear-thinning" in result.description.behaviour


def test_herschel_bulkley_recovery_with_noise() -> None:
    rng = np.random.default_rng(SEED)
    gdot = np.logspace(-2, 3, 40)
    truth = {"tau_0": 50.0, "K": 8.0, "n": 0.5}
    eta = MODELS["herschel_bulkley"].viscosity(gdot, *truth.values())
    eta = eta * np.exp(rng.normal(0.0, 0.03, gdot.size))  # 3 % multiplicative noise
    result = compare_models(gdot.tolist(), eta.tolist())

    assert result.best_model == "herschel_bulkley"
    fit = next(f for f in result.fits if f.model == "herschel_bulkley")
    for parameter in fit.parameters:
        assert parameter.std_error is not None and parameter.std_error > 0
        # Recovered within 4 linearised standard errors of the generating value.
        assert abs(parameter.value - truth[parameter.name]) < 4 * parameter.std_error
    assert fit.rmse_log == pytest.approx(0.03, abs=0.015)
    power_law = next(f for f in result.fits if f.model == "power_law")
    assert power_law.delta_aicc is not None and power_law.delta_aicc > 10


def test_cross_model_exact_recovery() -> None:
    gdot = np.logspace(-3, 4, 60)
    eta = MODELS["cross"].viscosity(gdot, 100.0, 0.01, 2.0, 0.8)
    params = _params(compare_models(gdot.tolist(), eta.tolist(), ["cross"]), "cross")
    assert params["eta_0"] == pytest.approx(100.0, rel=1e-4)
    assert params["eta_inf"] == pytest.approx(0.01, rel=1e-3)
    assert params["lambda"] == pytest.approx(2.0, rel=1e-4)
    assert params["m"] == pytest.approx(0.8, rel=1e-4)


def test_carreau_yasuda_exact_recovery() -> None:
    gdot = np.logspace(-3, 5, 80)
    eta = MODELS["carreau_yasuda"].viscosity(gdot, 50.0, 0.005, 1.5, 2.0, 0.35)
    params = _params(
        compare_models(gdot.tolist(), eta.tolist(), ["carreau_yasuda"]), "carreau_yasuda"
    )
    assert params["eta_0"] == pytest.approx(50.0, rel=1e-3)
    assert params["n"] == pytest.approx(0.35, rel=1e-3)
    assert params["lambda"] == pytest.approx(1.5, rel=1e-2)


def test_newtonian_fluid_is_recognised() -> None:
    rng = np.random.default_rng(SEED)
    gdot = np.logspace(0, 3, 20)
    eta = 0.9 * np.exp(rng.normal(0.0, 0.01, gdot.size))
    result = compare_models(gdot.tolist(), eta.tolist())
    assert result.best_model == "newtonian"
    assert "Newtonian" in result.description.behaviour
    assert _params(result, "newtonian")["mu"] == pytest.approx(0.9, rel=0.02)


def test_models_are_skipped_not_forced_when_data_are_insufficient() -> None:
    gdot = np.logspace(0, 2, 5)
    eta = MODELS["power_law"].viscosity(gdot, 3.0, 0.6)
    result = compare_models(gdot.tolist(), eta.tolist())
    carreau = next(f for f in result.fits if f.model == "carreau_yasuda")
    assert not carreau.fitted and "needs at least" in (carreau.reason_not_fitted or "")
    assert carreau.parameters == [] and carreau.aicc is None


def test_narrow_shear_rate_range_is_flagged() -> None:
    gdot = np.linspace(10.0, 40.0, 12)
    eta = MODELS["power_law"].viscosity(gdot, 3.0, 0.6)
    result = compare_models(gdot.tolist(), eta.tolist(), ["power_law"])
    assert any("less than one decade" in w for w in result.fits[0].warnings)


def test_spurious_yield_stress_is_flagged_for_fluid_without_yield() -> None:
    """Fitting Herschel-Bulkley to pure power-law data yields a numerically tiny tau_0;
    the engine must say the data do not support a yield stress."""
    gdot = np.logspace(-1, 3, 25)
    eta = MODELS["power_law"].viscosity(gdot, 12.5, 0.42)
    result = compare_models(gdot.tolist(), eta.tolist(), ["herschel_bulkley"])
    fit = result.fits[0]
    tau_0 = next(p for p in fit.parameters if p.name == "tau_0")
    lowest_stress = float(np.min(eta * gdot))
    assert tau_0.value < 1e-3 * lowest_stress
    assert any("do not support a yield stress" in w for w in fit.warnings)


@pytest.mark.parametrize(
    ("gdot", "eta", "message"),
    [
        ([1, 2, 3], [1, 1, 1], "at least 4"),
        ([1, 2, 3, 4], [1, 1, 1], "equal length"),
        ([1, 2, -3, 4], [1, 1, 1, 1], "strictly positive"),
        ([1, 2, 3, 4], [1, float("nan"), 1, 1], "NaN"),
        ([1, 1, 2, 2], [1, 1, 1, 1], "distinct"),
    ],
)
def test_invalid_flow_curves_are_rejected(
    gdot: list[float], eta: list[float], message: str
) -> None:
    with pytest.raises(RheologyInputError, match=message):
        compare_models(gdot, eta)


def test_unknown_model_name_is_rejected() -> None:
    with pytest.raises(RheologyInputError, match="unknown model"):
        compare_models([1, 2, 3, 4], [1, 1, 1, 1], ["maxwell"])
