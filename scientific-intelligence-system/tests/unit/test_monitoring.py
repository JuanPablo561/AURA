"""Drift detection and the advisory interval factor. SYNTHETIC scaled errors."""

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from sis.services import monitoring
from sis.services.experiments import Comparison

SEED = 20261203
START = datetime(2026, 1, 1, tzinfo=UTC)


def _series(
    scaled: list[float], level: float = 0.95, retrospective: bool = False
) -> list[tuple[datetime, Comparison]]:
    """Predictions of 10 +- 2 whose observation gives the requested scaled error."""
    out = []
    for day, u in enumerate(scaled):
        error = 2.0 * u
        out.append((START + timedelta(days=day), Comparison(
            prediction_id=f"{day:032x}", variable="y", unit="kPa", predicted=10.0,
            observed=10.0 - error, error=error, relative_error=None, interval_lower=8.0,
            interval_upper=12.0, interval_level=level, inside_interval=abs(u) <= 1,
            retrospective=retrospective,
        )))
    return out


def test_scaled_errors_are_time_ordered_and_skip_what_cannot_test_a_prediction() -> None:
    series = _series([0.5, -0.25, 1.5])
    rows = monitoring.scaled_errors([series[2], series[0], series[1]])
    assert [row[1] for row in rows] == [0.5, -0.25, 1.5]
    assert monitoring.scaled_errors(_series([0.5], retrospective=True)) == []
    no_interval = series[0][1].model_copy(update={"interval_lower": None, "interval_upper": None})
    assert monitoring.scaled_errors([(START, no_interval)]) == []


def test_drift_is_not_assessed_below_the_minimum() -> None:
    report = monitoring.drift(_series([0.1] * 11))
    assert report.assessed is False and report.drift_suspected is False
    assert report.n == 11 and report.trend_p_value is None and "at least 12" in report.message


def test_stable_errors_raise_no_alarm_and_constant_ones_do_not_crash() -> None:
    rng = np.random.default_rng(SEED)
    report = monitoring.drift(_series(rng.normal(0, 0.5, 40).tolist()))
    assert report.assessed and not report.drift_suspected
    assert report.trend_p_value is not None and report.trend_p_value > 0.025
    constant = monitoring.drift(_series([0.3] * 20))
    assert constant.assessed and not constant.drift_suspected


def test_growing_error_and_shifted_bias_are_each_detected() -> None:
    rng = np.random.default_rng(SEED)
    growing = monitoring.drift(_series(
        (rng.normal(0, 0.5, 40) * np.linspace(1, 4, 40)).tolist()
    ))
    assert growing.drift_suspected and growing.trend_p_value is not None
    assert growing.trend_p_value < 0.025 and "errors grow" in growing.message

    shifted = monitoring.drift(_series(
        np.concatenate([rng.normal(0, 0.3, 20), rng.normal(0.9, 0.3, 20)]).tolist()
    ))
    assert shifted.drift_suspected and shifted.shift_p_value is not None
    assert shifted.shift_p_value < 0.025 and "bias" in shifted.message
    assert shifted.median_scaled_error_later > shifted.median_scaled_error_earlier  # type: ignore[operator]


def test_calibration_factor_is_the_conformal_quantile() -> None:
    scaled = [0.1 * i for i in range(1, 41)]  # |u| = 0.1 .. 4.0
    report = monitoring.calibration(_series(scaled), drift_suspected=False)
    assert report.assessed and report.interval_level == 0.95 and report.min_required == 19
    rank = math.ceil(41 * 0.95)  # 39th smallest
    assert report.factor == pytest.approx(0.1 * rank)
    assert report.observed_coverage == pytest.approx(10 / 40)
    assert "too narrow" in report.message

    wide = monitoring.calibration(_series([0.01 * i for i in range(1, 41)]),
                                  drift_suspected=False)
    assert wide.factor is not None and wide.factor < 1 and "could be" in wide.message


def test_calibration_refuses_when_it_would_not_be_justified() -> None:
    few = monitoring.calibration(_series([0.5] * 18), drift_suspected=False)
    assert not few.assessed and few.factor is None and "at least 19" in few.message
    assert few.observed_coverage == 1.0
    drifting = monitoring.calibration(_series([0.5] * 30), drift_suspected=True)
    assert not drifting.assessed and drifting.factor is None and "drift" in drifting.message
    mixed = monitoring.calibration(
        [*_series([0.5] * 15), *_series([0.5] * 15, level=0.9)], drift_suspected=False
    )
    assert not mixed.assessed and mixed.min_required is None
    assert monitoring.calibration([], drift_suspected=False).n == 0


def test_unscaled_restores_the_models_own_interval() -> None:
    comparison = _series([1.5])[0][1]  # predicted 10 +- 2, observed 7: outside
    widened = comparison.model_copy(update={
        "interval_lower": 6.0, "interval_upper": 14.0, "inside_interval": True,
    })  # as stored with an applied factor of 2
    restored = monitoring.unscaled(widened, 2.0)
    assert (restored.interval_lower, restored.interval_upper) == (8.0, 12.0)
    assert restored.inside_interval is False
    assert monitoring.unscaled(comparison, 1.0) is comparison
    assert monitoring.scaled_errors([(START, restored)])[0][1] == pytest.approx(1.5)
