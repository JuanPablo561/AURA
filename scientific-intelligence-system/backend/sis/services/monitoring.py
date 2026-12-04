"""Monitoring of stored predictions over time: is the model drifting, and by how much
would its intervals have to be widened (or narrowed) to be honest?

Both questions are answered from *scaled errors*: (predicted - observed) divided by the
half-width of the prediction's own interval. A scaled error beyond +-1 is an observation
outside its interval. No distribution is assumed.

Drift (needs MIN_DRIFT_OBSERVATIONS, in time order of observation):
  - growing error: Kendall's tau between time order and |scaled error|, one-sided;
  - shifted bias: Mann-Whitney U between the earlier and the later half, two-sided.
  Two tests, so each is held to SIGNIFICANCE / 2 (Bonferroni).

Calibration factor (split-conformal): the smallest k such that at least
ceil((n + 1) * level) of the n observations fall inside intervals scaled by k. It is not
computed when drift is suspected, because it assumes the errors are exchangeable.

Nothing here changes a prediction or a model. The project owner can apply the factor
to the intervals of new predictions (see the interval-calibration routes); stored
predictions are never touched. Points are measured where a
researcher chose to predict, so neither result extends beyond such points.
"""

import math
from collections.abc import Sequence
from datetime import datetime

import numpy as np
from pydantic import Field
from scipy import stats

from sis.contracts import SISModel
from sis.services.experiments import Comparison

MIN_DRIFT_OBSERVATIONS = 12
SIGNIFICANCE = 0.05


class DriftReport(SISModel):
    n: int
    min_required: int = MIN_DRIFT_OBSERVATIONS
    assessed: bool
    trend_tau: float | None = Field(
        default=None, description="Kendall's tau of |scaled error| against time order."
    )
    trend_p_value: float | None = None
    median_scaled_error_earlier: float | None = None
    median_scaled_error_later: float | None = None
    shift_p_value: float | None = None
    drift_suspected: bool = False
    message: str


class CalibrationReport(SISModel):
    n: int
    min_required: int | None = Field(description="None when the interval levels are mixed.")
    assessed: bool
    interval_level: float | None = None
    observed_coverage: float | None = None
    factor: float | None = Field(
        default=None,
        description="Multiply interval half-widths by this for the stated coverage, "
                    "assuming future errors resemble these.",
    )
    message: str


def scaled_errors(
    comparisons: Sequence[tuple[datetime, Comparison]]
) -> list[tuple[datetime, float, float]]:
    """(time, scaled error, interval level) for comparisons that can test a prediction
    and have an interval of non-zero width, in time order."""
    rows = []
    for when, c in comparisons:
        if c.retrospective or c.interval_lower is None or c.interval_upper is None:
            continue
        half = (c.interval_upper - c.interval_lower) / 2
        if half <= 0 or c.interval_level is None:
            continue
        rows.append((when, c.error / half, c.interval_level))
    return sorted(rows, key=lambda row: row[0])


def unscaled(comparison: Comparison, factor: float) -> Comparison:
    """The comparison as it would read against the model's own interval, for a
    prediction whose stored interval was scaled by ``factor``. Monitoring always judges
    the model's own intervals, so a factor estimated later replaces the applied one
    instead of compounding with it."""
    if factor == 1.0 or comparison.interval_lower is None or comparison.interval_upper is None:
        return comparison
    half = (comparison.interval_upper - comparison.interval_lower) / 2 / factor
    lower, upper = comparison.predicted - half, comparison.predicted + half
    return comparison.model_copy(update={
        "interval_lower": lower, "interval_upper": upper,
        "inside_interval": lower <= comparison.observed <= upper,
    })


def drift(comparisons: Sequence[tuple[datetime, Comparison]]) -> DriftReport:
    u = np.array([row[1] for row in scaled_errors(comparisons)])
    n = len(u)
    if n < MIN_DRIFT_OBSERVATIONS:
        return DriftReport(
            n=n, assessed=False,
            message=f"{n} usable observation(s); at least {MIN_DRIFT_OBSERVATIONS} are "
                    "needed before drift can be assessed.",
        )
    earlier, later = u[: n // 2], u[n // 2:]
    if np.ptp(np.abs(u)) == 0:
        tau, p_trend = 0.0, 1.0
    else:
        trend = stats.kendalltau(np.arange(n), np.abs(u), alternative="greater")
        tau, p_trend = float(trend.statistic), float(trend.pvalue)
    p_shift = 1.0 if np.ptp(u) == 0 else float(
        stats.mannwhitneyu(earlier, later, alternative="two-sided").pvalue
    )
    growing, shifted = p_trend < SIGNIFICANCE / 2, p_shift < SIGNIFICANCE / 2
    if growing or shifted:
        found = " and ".join(
            text for flag, text in (
                (growing, "errors grow over time"),
                (shifted, "the bias of later predictions differs from earlier ones"),
            ) if flag
        )
        message = (
            f"Drift suspected: {found}. The process, the instrument or the material may "
            "have changed; check before relying on new predictions. Consider proposing "
            "a model update with the recent observations."
        )
    else:
        message = (
            f"No drift detected in {n} observations. Small or recent changes can go "
            "unnoticed with this few."
        )
    return DriftReport(
        n=n, assessed=True, trend_tau=tau, trend_p_value=p_trend,
        median_scaled_error_earlier=float(np.median(earlier)),
        median_scaled_error_later=float(np.median(later)), shift_p_value=p_shift,
        drift_suspected=growing or shifted, message=message,
    )


def calibration(
    comparisons: Sequence[tuple[datetime, Comparison]], *, drift_suspected: bool
) -> CalibrationReport:
    rows = scaled_errors(comparisons)
    n = len(rows)
    levels = {row[2] for row in rows}
    if len(levels) != 1:
        return CalibrationReport(
            n=n, min_required=None, assessed=False,
            message="No usable observation yet." if not rows else
                    "The predictions state different interval levels; a single factor "
                    "cannot be estimated for them together.",
        )
    level = levels.pop()
    needed = math.ceil(level / (1 - level))  # smallest n with ceil((n+1)*level) <= n
    size = np.abs(np.array([row[1] for row in rows]))
    coverage = float(np.mean(size <= 1))
    if n < needed:
        return CalibrationReport(
            n=n, min_required=needed, assessed=False, interval_level=level,
            observed_coverage=coverage,
            message=f"{n} usable observation(s); a factor for {level:.0%} intervals "
                    f"needs at least {needed}.",
        )
    if drift_suspected:
        return CalibrationReport(
            n=n, min_required=needed, assessed=False, interval_level=level,
            observed_coverage=coverage,
            message="Not computed: drift is suspected, so past errors are not a guide "
                    "to future ones.",
        )
    factor = float(np.sort(size)[math.ceil((n + 1) * level) - 1])
    if factor > 1:
        advice = f"are too narrow: about {factor:.3g} times wider would be honest"
    elif factor < 1:
        advice = f"could be about {factor:.3g} times their width"
    else:
        advice = "need no change"
    return CalibrationReport(
        n=n, min_required=needed, assessed=True, interval_level=level,
        observed_coverage=coverage, factor=factor,
        message=f"On these {n} observations the model's own intervals {advice}.",
    )
