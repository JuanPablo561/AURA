"""Predictive engine checks against closed-form results and known generating functions.

All data here are SYNTHETIC, generated from known functions with a fixed seed. They test
that the mathematics is right (parameter recovery, exact intervals, coverage, gradients),
not that any model describes a real material.
"""

from typing import Any

import numpy as np
import pytest
from scipy import stats

from sis.contracts import ExtrapolationRisk
from sis.engines.predictive.engine import (
    InsufficientDataError,
    PredictiveInputError,
    ValidityDomain,
    fit_and_predict,
    regression_metrics,
)
from sis.engines.predictive.models import (
    GaussianProcessRegression,
    ModelNotFittableError,
    PolynomialRegression,
)

SEED = 20261203


def _run(x: np.ndarray, y: np.ndarray, **kwargs: Any) -> Any:
    names = [f"x{j + 1}" for j in range(x.shape[1])]
    return fit_and_predict(
        input_names=names, input_units=["dimensionless"] * x.shape[1], inputs=x.tolist(),
        output_name="y", output_unit="kPa", outputs=y.tolist(), is_synthetic=True,
        **{"seed": SEED, **kwargs},
    )


# ---- least squares ----------------------------------------------------------------------


def test_linear_regression_recovers_generating_coefficients() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(-2, 5, size=(200, 2))
    y = 2.0 + 3.0 * x[:, 0] - 1.5 * x[:, 1] + rng.normal(0, 0.5, 200)
    model = PolynomialRegression(1)
    model.fit_arrays(x, y)
    assert model.residual_std == pytest.approx(0.5, rel=0.15)
    # Coefficients live in standardised units; check through predictions instead.
    grid = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    mean = model.predict_distribution(grid).mean
    assert mean[0] == pytest.approx(2.0, abs=0.15)
    assert mean[1] - mean[0] == pytest.approx(3.0, abs=0.06)
    assert mean[2] - mean[0] == pytest.approx(-1.5, abs=0.06)


def test_prediction_interval_matches_textbook_formula_for_simple_regression() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 10, 25)
    y = 1.0 + 0.7 * x + rng.normal(0, 0.8, 25)
    model = PolynomialRegression(1)
    model.fit_arrays(x[:, None], y)
    x0 = 12.5
    dist = model.predict_distribution(np.array([[x0]]))

    n = x.size
    slope, intercept = np.polyfit(x, y, 1)
    s = np.sqrt(np.sum((y - intercept - slope * x) ** 2) / (n - 2))
    sxx = np.sum((x - x.mean()) ** 2)
    expected_half = stats.t.ppf(0.975, n - 2) * s * np.sqrt(
        1 + 1 / n + (x0 - x.mean()) ** 2 / sxx
    )
    assert dist.mean[0] == pytest.approx(intercept + slope * x0, rel=1e-10)
    assert dist.half_width(0.95)[0] == pytest.approx(expected_half, rel=1e-10)
    assert dist.std_noise[0] == pytest.approx(s, rel=1e-10)


def test_ols_prediction_intervals_have_nominal_coverage_over_repeated_experiments() -> None:
    rng = np.random.default_rng(SEED)
    inside, runs = 0, 600
    for _ in range(runs):
        x = rng.uniform(0, 1, size=(20, 2))
        y = 1.0 + 2.0 * x[:, 0] - x[:, 1] + rng.normal(0, 0.3, 20)
        model = PolynomialRegression(1)
        model.fit_arrays(x, y)
        x_new = rng.uniform(0, 1, size=(1, 2))
        y_new = 1.0 + 2.0 * x_new[0, 0] - x_new[0, 1] + rng.normal(0, 0.3)
        dist = model.predict_distribution(x_new)
        inside += abs(y_new - dist.mean[0]) <= dist.half_width(0.95)[0]
    # Binomial(600, 0.95): standard deviation 0.0089, so +-3.5 sd.
    assert 0.919 <= inside / runs <= 0.981


def test_quadratic_reproduces_an_exact_quadratic_surface() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(-1, 1, size=(40, 2))
    truth = lambda p: 1 + p[:, 0] - 2 * p[:, 1] + 0.5 * p[:, 0] ** 2 + 3 * p[:, 0] * p[:, 1]  # noqa: E731
    model = PolynomialRegression(2)
    model.fit_arrays(x, truth(x))
    probe = rng.uniform(-1, 1, size=(10, 2))
    assert model.predict_distribution(probe).mean == pytest.approx(truth(probe), abs=1e-9)


def test_predictions_do_not_depend_on_the_unit_of_an_input() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0.1, 0.5, size=(30, 2))  # first column: a nozzle diameter in mm, say
    y = np.sin(6 * x[:, 0]) + x[:, 1] + rng.normal(0, 0.05, 30)
    probe = rng.uniform(0.1, 0.5, size=(5, 2))
    scale = np.array([1e-3, 1.0])  # the same diameters in metres
    for make in (lambda: PolynomialRegression(2), lambda: GaussianProcessRegression(seed=SEED)):
        a, b = make(), make()
        a.fit_arrays(x, y)
        b.fit_arrays(x * scale, y)
        da, db = a.predict_distribution(probe), b.predict_distribution(probe * scale)
        assert db.mean == pytest.approx(da.mean, rel=1e-6, abs=1e-8)
        assert db.std_total == pytest.approx(da.std_total, rel=1e-5, abs=1e-8)


def test_collinear_inputs_are_refused_not_fitted() -> None:
    x1 = np.linspace(0, 1, 20)
    x = np.column_stack([x1, 2 * x1 + 1])
    with pytest.raises(ModelNotFittableError, match="collinear"):
        PolynomialRegression(1).fit_arrays(x, x1)


# ---- Gaussian process -------------------------------------------------------------------


def test_gp_gradient_matches_finite_differences() -> None:
    rng = np.random.default_rng(SEED)
    z = rng.normal(size=(15, 2))
    t = rng.normal(size=15)
    sq = GaussianProcessRegression._sq_diffs(z, z)
    nlml = GaussianProcessRegression.negative_log_marginal_likelihood
    for theta in (np.array([0.0, 0.0, 0.0, -1.0]), np.array([0.7, -0.4, 0.3, -2.0])):
        # A central difference with a larger step avoids subtracting almost
        # identical Cholesky objective values at machine-precision spacing.
        step = 1e-5
        numerical_gradient = [
            (nlml(theta + delta, sq, t)[0] - nlml(theta - delta, sq, t)[0]) / (2 * step)
            for delta in step * np.eye(theta.size)
        ]
        np.testing.assert_allclose(nlml(theta, sq, t)[1], numerical_gradient, rtol=0, atol=1e-6)


def test_gp_recovers_a_smooth_nonlinear_function_and_its_noise_level() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 6, size=(50, 1))
    y = np.sin(x[:, 0]) + rng.normal(0, 0.1, 50)
    model = GaussianProcessRegression(seed=SEED)
    model.fit_arrays(x, y)
    grid = np.linspace(0.2, 5.8, 200)[:, None]
    dist = model.predict_distribution(grid)
    assert np.sqrt(np.mean((dist.mean - np.sin(grid[:, 0])) ** 2)) < 0.06
    assert model.noise_std == pytest.approx(0.1, rel=0.4)
    assert model.at_bounds() == []
    # Fresh noisy observations fall inside the 95 % interval about 95 % of the time.
    fresh = np.sin(grid[:, 0]) + rng.normal(0, 0.1, 200)
    coverage = np.mean(np.abs(fresh - dist.mean) <= dist.half_width(0.95))
    assert 0.90 <= coverage <= 0.99


def test_gp_interpolates_noise_free_data_and_widens_away_from_it() -> None:
    x = np.linspace(0, 4, 12)[:, None]
    y = np.cos(x[:, 0])
    model = GaussianProcessRegression(seed=SEED)
    model.fit_arrays(x, y)
    at_data = model.predict_distribution(x)
    assert at_data.mean == pytest.approx(y, abs=5e-3)
    far = model.predict_distribution(np.array([[2.0], [12.0]]))
    assert far.std_mean[1] > 10 * far.std_mean[0]
    # Far from every observation the mean falls back to the average of the data.
    assert far.mean[1] == pytest.approx(y.mean(), abs=0.05)


def test_gp_refuses_datasets_beyond_its_row_limit() -> None:
    x = np.linspace(0, 1, 401)[:, None]
    with pytest.raises(ModelNotFittableError, match="limited to 400"):
        GaussianProcessRegression().fit_arrays(x, np.sin(x[:, 0]))


def test_model_port_returns_intervals_and_validity_domain() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 1, size=(20, 1))
    model = PolynomialRegression(1)
    model.fit(x.tolist(), (2 * x[:, 0] + rng.normal(0, 0.1, 20)).tolist())
    values, estimates = model.predict([[0.5]])
    assert estimates is not None and estimates[0].interval_level == 0.95
    assert estimates[0].interval_lower < values[0] < estimates[0].interval_upper  # type: ignore[operator]
    assert model.in_validity_domain([0.5]) and not model.in_validity_domain([1.5])
    assert model.descriptor.family == "linear_regression"


# ---- metrics and domain -----------------------------------------------------------------


def test_metrics_against_hand_computed_values() -> None:
    observed = np.array([1.0, 2.0, 3.0, 4.0])
    predicted = np.array([1.5, 2.0, 2.0, 5.0])
    m = regression_metrics(observed, predicted)
    assert m["mae"] == pytest.approx(0.625)
    assert m["mse"] == pytest.approx(0.5625)
    assert m["rmse"] == pytest.approx(0.75)
    assert m["r2"] == pytest.approx(1 - 2.25 / 5.0)
    assert m["mean_relative_error"] == pytest.approx((0.5 + 0 + 1 / 3 + 0.25) / 4)
    assert m["max_abs_error"] == pytest.approx(1.0)
    assert regression_metrics(np.array([0.0, 1.0]), np.array([0.0, 1.0]))[
        "mean_relative_error"
    ] is None
    assert regression_metrics(np.array([2.0, 2.0]), np.array([1.0, 3.0]))["r2"] is None


def test_validity_domain_labels() -> None:
    rng = np.random.default_rng(SEED)
    a = rng.uniform(0, 10, 200)
    x = np.column_stack([a, a + rng.normal(0, 0.3, 200)])  # strongly correlated inputs
    domain = ValidityDomain(x, ["a", "b"])
    assert domain.assess(np.array([5.0, 5.0]))[0] is ExtrapolationRisk.IN_DOMAIN
    risk, notes = domain.assess(np.array([10.5, 10.4]))
    assert risk is ExtrapolationRisk.BORDERLINE and "just outside" in notes[0]
    risk, notes = domain.assess(np.array([20.0, 5.0]))
    assert risk is ExtrapolationRisk.EXTRAPOLATION and "never checked" in notes[0]
    # Each coordinate is in range, but the combination was never observed.
    risk, notes = domain.assess(np.array([1.0, 9.0]))
    assert risk is ExtrapolationRisk.BORDERLINE and "combination" in notes[0]


# ---- whole procedure --------------------------------------------------------------------


def test_linear_data_select_the_linear_model_by_parsimony() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 10, size=(60, 2))
    y = 5 + 2 * x[:, 0] - x[:, 1] + rng.normal(0, 0.5, 60)
    report = _run(x, y, query_points=[[5.0, 5.0], [30.0, 5.0]])
    assert report.selected_model == "linear"
    assert report.test_metrics.skill_vs_baseline > 0.8
    assert report.test_metrics.r2 is not None and report.test_metrics.r2 > 0.9
    inside, outside = report.predictions
    assert inside.value == pytest.approx(10.0, abs=0.4)
    assert inside.interval_lower < 10.0 < inside.interval_upper
    assert inside.extrapolation_risk is ExtrapolationRisk.IN_DOMAIN
    assert outside.extrapolation_risk is ExtrapolationRisk.EXTRAPOLATION
    assert (outside.interval_upper - outside.interval_lower) > (
        inside.interval_upper - inside.interval_lower
    )
    assert any("extrapolation" in w for w in report.warnings)
    kinds = {u.kind for u in inside.uncertainty}
    assert kinds == {"aleatoric", "epistemic"}
    assert report.data.is_synthetic and any("synthetic" in item for item in report.limitations)


def test_nonlinear_data_select_the_gaussian_process() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 6, size=(60, 1))
    y = np.sin(2 * x[:, 0]) + rng.normal(0, 0.1, 60)
    report = _run(x, y, query_points=[[3.0]])
    assert report.selected_model == "gaussian_process"
    by_model = {c.model: c for c in report.candidates}
    assert by_model["gaussian_process"].cv_rmse < 0.5 * by_model["linear"].cv_rmse
    assert report.predictions[0].value == pytest.approx(np.sin(6.0), abs=0.15)
    assert report.final_model.parameters["noise_std (output units)"] == pytest.approx(
        0.1, rel=0.5
    )


def test_pure_noise_falls_back_to_the_baseline_with_a_warning() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 1, size=(40, 2))
    y = rng.normal(10, 1, 40)
    report = _run(x, y, query_points=[[0.5, 0.5]])
    assert report.selected_model == "mean_baseline"
    assert any("No model beat the mean baseline" in w for w in report.warnings)
    assert report.test_metrics.skill_vs_baseline == pytest.approx(0.0, abs=1e-12)
    # The flexible model had the lower cross-validated error by chance; it must not win.
    by_model = {c.model: c.cv_rmse for c in report.candidates}
    assert by_model["gaussian_process"] < by_model["mean_baseline"]


def test_same_seed_reproduces_the_report_and_another_seed_changes_the_split() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 1, size=(30, 1))
    y = 3 * x[:, 0] + rng.normal(0, 0.2, 30)
    first, second = _run(x, y, query_points=[[0.4]]), _run(x, y, query_points=[[0.4]])
    assert first.model_dump() == second.model_dump()
    other = _run(x, y, seed=7)
    assert other.test_metrics.rmse != first.test_metrics.rmse
    assert other.data.content_sha256 == first.data.content_sha256


def test_too_little_or_degenerate_data_is_refused() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 1, size=(9, 1))
    with pytest.raises(InsufficientDataError, match="reliable prediction cannot be made"):
        _run(x, x[:, 0])
    x = rng.uniform(0, 1, size=(20, 2))
    x[:, 1] = 3.0
    with pytest.raises(InsufficientDataError, match="never change"):
        _run(x, x[:, 0])
    with pytest.raises(InsufficientDataError, match="identical in every row"):
        _run(rng.uniform(0, 1, size=(20, 1)), np.full(20, 2.0))


def test_models_that_cannot_be_fitted_are_reported_with_their_reason() -> None:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 1, size=(12, 3))  # 9 training rows: too few for a 10-term quadratic
    y = x @ np.array([1.0, 2.0, 3.0]) + rng.normal(0, 0.05, 12)
    report = _run(x, y)
    quadratic = next(c for c in report.candidates if c.model == "quadratic")
    assert not quadratic.evaluated and "needs at least" in (quadratic.reason_not_evaluated or "")
    assert report.selected_model != "quadratic"


def test_malformed_requests_are_rejected() -> None:
    x = np.random.default_rng(SEED).uniform(0, 1, size=(20, 1))
    y = x[:, 0].copy()
    with pytest.raises(PredictiveInputError, match="unknown model"):
        _run(x, y, models=["neural_network"])
    bad = y.copy()
    bad[3] = np.nan
    with pytest.raises(PredictiveInputError, match="NaN"):
        _run(x, bad)
    with pytest.raises(PredictiveInputError, match="same number"):
        _run(x, y[:-1])
    with pytest.raises(PredictiveInputError, match="test_fraction"):
        _run(x, y, test_fraction=0.9)
