"""Predictive Intelligence Engine: compare models, evaluate on held-out rows, predict.

One call does the whole, reproducible procedure for a small tabular dataset:

1. validate the data and refuse when a reliable prediction cannot be made;
2. hold out a test set that is never used to choose anything. By default a seeded
   shuffle of the rows. With one group label per row (sample, batch, donor, print run),
   whole groups are held out and cross-validation folds are whole groups. With one time
   value per row, the latest rows are held out and cross-validation only ever fits on
   rows earlier than the ones it scores;
3. cross-validate every candidate model on the remaining rows and choose the simplest
   model that is not clearly worse than the best one (paired one-standard-error rule on
   the out-of-fold squared errors), so a flexible model must earn its place;
4. evaluate the chosen model once on the test set (MAE, RMSE, R2, interval coverage)
   next to the mean baseline;
5. refit the chosen model on all rows and predict the requested points with a
   prediction interval, separate noise and mean uncertainty, and an extrapolation label.

The procedure also counts rows that share their input values with another row and, on a
random split, warns when such replicates sit on both sides of the split.

Not implemented: groups and time order together; a between-group variance term in the
intervals (they stay row-level, so they can be too narrow for a new group); time-series
models (lags, trends) - time order only changes how the model is tested.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray
from pydantic import Field

from sis.contracts import SISModel, UncertaintyEstimate, UncertaintyKind
from sis.contracts.prediction import ExtrapolationRisk
from sis.engines.predictive.models import (
    ENGINE_VERSION,
    MODEL_NAMES,
    Distribution,
    GaussianProcessRegression,
    ModelNotFittableError,
    PolynomialRegression,
    RegressionModel,
    make_model,
)

Array = NDArray[np.float64]

MIN_ROWS = 10
MIN_TEST_ROWS = 3
MIN_GROUPS = 5  # one or more held out, at least three left to cross-validate on
MIN_TRAIN_GROUPS = 3
BORDERLINE_MARGIN = 0.10
COVERAGE_LEVELS: tuple[float, ...] = (0.5, 0.8, 0.9, 0.95)


class InsufficientDataError(ValueError):
    """The data do not allow a reliable prediction; nothing is returned."""


class PredictiveInputError(ValueError):
    """The request is malformed (shapes, names, non-finite values)."""


# ---- result contracts -------------------------------------------------------------------


class VariableSummary(SISModel):
    name: str
    unit: str
    minimum: float
    maximum: float


class SplitKind(StrEnum):
    RANDOM = "random"
    GROUPED = "grouped"
    TIME_ORDERED = "time_ordered"


class SplitSummary(SISModel):
    """How the rows were divided, and what was found about repeated rows."""

    kind: SplitKind
    n_groups: int | None = Field(default=None, description="Distinct groups; grouped only.")
    n_test_groups: int | None = None
    cv_folds: int
    replicated_rows: int = Field(
        description="Rows whose input values are identical to those of another row."
    )
    test_rows_with_replicate_in_train: int = Field(
        description="Held-out rows whose exact input values also occur in the training "
                    "rows. Such rows test replicate scatter, not prediction at a new "
                    "condition."
    )


class DataSummary(SISModel):
    n_rows: int
    n_train: int
    n_test: int
    split: SplitSummary | None = Field(
        default=None, description="None only on reports stored before splits were recorded."
    )
    is_synthetic: bool
    content_sha256: str = Field(description="SHA-256 of the submitted numbers and names.")
    inputs: list[VariableSummary]
    output: VariableSummary


class CandidateEvaluation(SISModel):
    model: str
    evaluated: bool
    reason_not_evaluated: str | None = None
    cv_folds: int | None = None
    cv_rmse: float | None = None
    cv_mae: float | None = None
    warnings: list[str] = Field(default_factory=list)


class CoveragePoint(SISModel):
    nominal: float
    observed: float


class HeldOutMetrics(SISModel):
    """Computed once, on rows never used to fit or to choose the model."""

    n: int
    mae: float
    mse: float
    rmse: float
    r2: float | None = Field(description="None when the held-out outputs do not vary.")
    mean_relative_error: float | None = Field(
        description="Mean |error| / |observed|; None when an observed value is zero."
    )
    max_abs_error: float
    interval_level: float
    interval_coverage: float = Field(description="Share of held-out rows inside the interval.")
    mean_interval_width: float
    coverage_by_level: list[CoveragePoint]
    calibration_error: float = Field(
        description="Mean absolute gap between nominal and observed coverage over the levels."
    )
    baseline_rmse: float = Field(description="RMSE of the mean baseline on the same rows.")
    skill_vs_baseline: float = Field(description="1 - rmse / baseline_rmse; <= 0 is no skill.")


class PointPrediction(SISModel):
    inputs: dict[str, float]
    value: float
    unit: str
    interval_lower: float
    interval_upper: float
    interval_level: float
    uncertainty: list[UncertaintyEstimate]
    extrapolation_risk: ExtrapolationRisk
    domain_notes: list[str] = Field(default_factory=list)


class FittedModelSummary(SISModel):
    model: str
    family: str
    n_rows_fitted: int
    parameters: dict[str, float] = Field(
        description="In internal standardised input units unless the name says otherwise."
    )
    assumptions: list[str]


class PredictionReport(SISModel):
    engine: str = "predictive"
    engine_version: str = ENGINE_VERSION
    epistemic_class: str = "prediction"
    random_seed: int
    data: DataSummary
    candidates: list[CandidateEvaluation]
    selected_model: str
    selection_note: str
    test_metrics: HeldOutMetrics
    final_model: FittedModelSummary
    predictions: list[PointPrediction]
    validity_domain: str
    limitations: list[str]
    warnings: list[str]


# ---- validity domain --------------------------------------------------------------------


class ValidityDomain:
    """Where the fitting data lie: per-input ranges and their joint cloud."""

    def __init__(self, x: Array, names: Sequence[str]) -> None:
        self.names = list(names)
        self.minimum, self.maximum = x.min(axis=0), x.max(axis=0)
        self._mean = x.mean(axis=0)
        self._precision: Array | None = None
        self._max_distance = 0.0
        if x.shape[1] >= 2:
            covariance = np.cov(x, rowvar=False)
            if np.linalg.cond(covariance) < 1e12:
                self._precision = np.linalg.inv(covariance)
                self._max_distance = float(self._distance(x).max())

    def _distance(self, x: Array) -> Array:
        assert self._precision is not None
        centred = x - self._mean
        return np.asarray(np.einsum("ij,jk,ik->i", centred, self._precision, centred))

    def assess(self, point: Array) -> tuple[ExtrapolationRisk, list[str]]:
        notes: list[str] = []
        risk = ExtrapolationRisk.IN_DOMAIN
        span = self.maximum - self.minimum
        for j, name in enumerate(self.names):
            low, high, value = float(self.minimum[j]), float(self.maximum[j]), float(point[j])
            if low <= value <= high:
                continue
            excess = (low - value if value < low else value - high) / float(span[j])
            if excess <= BORDERLINE_MARGIN:
                if risk is ExtrapolationRisk.IN_DOMAIN:
                    risk = ExtrapolationRisk.BORDERLINE
                notes.append(
                    f"{name}={value:g} is just outside the fitted range [{low:g}, {high:g}]"
                )
            else:
                risk = ExtrapolationRisk.EXTRAPOLATION
                notes.append(
                    f"{name}={value:g} is outside the fitted range [{low:g}, {high:g}] by "
                    f"{excess:.0%} of its width: the model was never checked there"
                )
        if risk is ExtrapolationRisk.IN_DOMAIN and self._precision is not None:
            distance = float(self._distance(point[None, :])[0])
            if distance > self._max_distance:
                risk = ExtrapolationRisk.BORDERLINE
                notes.append(
                    "each input is within its own range, but this combination lies outside "
                    "the cloud of fitted points (Mahalanobis distance beyond every fitted row)"
                )
        return risk, notes


# ---- metrics ----------------------------------------------------------------------------


def regression_metrics(observed: Array, predicted: Array) -> dict[str, float | None]:
    """MAE, MSE, RMSE, R2, mean relative error and largest error on one set of rows."""
    error = predicted - observed
    mse = float(np.mean(error**2))
    total = float(np.sum((observed - observed.mean()) ** 2))
    return {
        "mae": float(np.mean(np.abs(error))),
        "mse": mse,
        "rmse": float(np.sqrt(mse)),
        "r2": 1.0 - float(np.sum(error**2)) / total if total > 0 else None,
        "mean_relative_error": (
            float(np.mean(np.abs(error) / np.abs(observed))) if np.all(observed != 0) else None
        ),
        "max_abs_error": float(np.max(np.abs(error))),
    }


def interval_coverage(observed: Array, dist: Distribution, level: float) -> float:
    half = dist.half_width(level)
    return float(np.mean(np.abs(observed - dist.mean) <= half))


# ---- procedure --------------------------------------------------------------------------




Index = NDArray[np.intp]


def _folds(n: int, seed: int) -> list[Index]:
    order = np.random.default_rng(seed + 1).permutation(n)
    k = 5 if n >= 15 else n  # leave-one-out on very small sets
    return [np.asarray(part, dtype=np.intp) for part in np.array_split(order, k)]


@dataclass(frozen=True)
class SplitPlan:
    """Row indices of a split. ``folds`` are (fit, score) pairs of positions within
    ``train``; a training row is scored at most once."""

    kind: SplitKind
    train: Index
    test: Index
    folds: list[tuple[Index, Index]]
    n_groups: int | None = None
    n_test_groups: int | None = None


def split_rows(
    n: int, seed: int, test_fraction: float, *,
    groups: Sequence[str] | None = None, order: Sequence[float] | None = None,
) -> SplitPlan:
    """Decide which rows are held out and how the rest are cross-validated."""
    if groups is not None and order is not None:
        raise PredictiveInputError(
            "give group labels or a time order, not both: splitting by groups within a "
            "time order is not implemented"
        )
    target = max(MIN_TEST_ROWS, int(round(test_fraction * n)))
    everything = np.arange(n)
    if groups is not None:
        if len(groups) != n:
            raise PredictiveInputError("one group label per row is needed")
        labels, member = np.unique(np.asarray(groups, dtype=str), return_inverse=True)
        if labels.size < MIN_GROUPS:
            raise InsufficientDataError(
                f"{labels.size} distinct group(s): at least {MIN_GROUPS} are needed to "
                "hold whole groups out and still compare models on the rest."
            )
        shuffled = np.random.default_rng(seed).permutation(labels.size)
        sizes = np.cumsum(np.bincount(member, minlength=labels.size)[shuffled])
        n_test_groups = int(np.searchsorted(sizes, target) + 1)
        if labels.size - n_test_groups < MIN_TRAIN_GROUPS:
            raise InsufficientDataError(
                f"holding out {target} rows takes {n_test_groups} of the {labels.size} "
                f"groups and leaves fewer than {MIN_TRAIN_GROUPS} to fit on. Add groups, "
                "or split large groups if their rows really are independent."
            )
        test = everything[np.isin(member, shuffled[:n_test_groups])]
        train = everything[~np.isin(member, shuffled[:n_test_groups])]
        train_groups = shuffled[n_test_groups:]
        parts = np.array_split(
            train_groups[np.random.default_rng(seed + 1).permutation(train_groups.size)],
            min(5, train_groups.size),
        )
        folds = [
            (np.flatnonzero(~np.isin(member[train], part)),
             np.flatnonzero(np.isin(member[train], part)))
            for part in parts
        ]
        return SplitPlan(SplitKind.GROUPED, train, test, folds, int(labels.size), n_test_groups)
    if order is not None:
        when = np.asarray(order, dtype=float)
        if when.shape != (n,):
            raise PredictiveInputError("one time value per row is needed")
        if not np.all(np.isfinite(when)):
            raise PredictiveInputError("time values must be finite numbers")
        by_time = np.argsort(when, kind="stable")
        # Rows measured at the same time stay together: the cut moves back to the start
        # of the session it would otherwise fall inside.
        cut = int(np.searchsorted(when[by_time], when[by_time[n - target]], side="left"))
        if cut == 0:
            raise InsufficientDataError(
                "the latest rows all carry the same time as the earliest ones: there is "
                "no earlier period to fit on."
            )
        train, test = by_time[:cut], by_time[cut:]
        # Expanding window: fit on everything before a block, score the block. The first
        # half of the training period is only fitted on.
        start = int(np.ceil(cut / 2))
        blocks = np.array_split(np.arange(start, cut), min(4, cut - start))
        folds = [(np.arange(0, int(block[0])), block) for block in blocks if block.size]
        return SplitPlan(SplitKind.TIME_ORDERED, train, test, folds)
    shuffled = np.random.default_rng(seed).permutation(n)
    test, train = shuffled[:target], shuffled[target:]
    folds = [
        (np.setdiff1d(np.arange(train.size), held_out), held_out)
        for held_out in _folds(train.size, seed)
    ]
    return SplitPlan(SplitKind.RANDOM, train, test, folds)


def _replicates(x: Array, train: Index, test: Index) -> tuple[int, int]:
    """(rows sharing their inputs with another row, test rows whose inputs occur in train)."""
    _, inverse, counts = np.unique(x, axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    in_train = np.isin(inverse[test], inverse[train])
    return int(np.sum(counts[inverse] > 1)), int(np.sum(in_train))


def _cross_validate(
    name: str, x: Array, y: Array, seed: int, folds: Sequence[tuple[Index, Index]]
) -> tuple[CandidateEvaluation, Array | None]:
    """Out-of-fold evaluation; also returns the squared error of every scored training
    row, in row order."""
    predicted = np.full_like(y, np.nan)
    try:
        for keep, held_out in folds:
            model = make_model(name, seed)
            model.fit_arrays(x[keep], y[keep])
            predicted[held_out] = model.predict_distribution(x[held_out]).mean
    except ModelNotFittableError as exc:
        return CandidateEvaluation(
            model=name, evaluated=False, reason_not_evaluated=str(exc)
        ), None
    scored = ~np.isnan(predicted)
    metrics = regression_metrics(y[scored], predicted[scored])
    assert metrics["rmse"] is not None and metrics["mae"] is not None
    return CandidateEvaluation(
        model=name, evaluated=True, cv_folds=len(folds), cv_rmse=metrics["rmse"],
        cv_mae=metrics["mae"],
    ), np.asarray((predicted[scored] - y[scored]) ** 2, dtype=float)


def _select(squared_errors: dict[str, Array], complexity: dict[str, int]) -> str:
    """Paired one-standard-error rule. Start from the model with the lowest cross-validated
    MSE; prefer any simpler model whose mean squared error exceeds it by no more than one
    standard error of the row-wise difference. Chance improvements of a flexible model
    over a simple one are therefore not rewarded."""
    best = min(squared_errors, key=lambda name: float(squared_errors[name].mean()))
    for name in sorted(squared_errors, key=lambda name: complexity[name]):
        if name == best:
            break
        difference = squared_errors[name] - squared_errors[best]
        standard_error = float(difference.std(ddof=1)) / float(np.sqrt(difference.size))
        if float(difference.mean()) <= standard_error:
            return name
    return best


def content_hash(names: Sequence[str], units: Sequence[str], x: Array, y: Array) -> str:
    """SHA-256 of a table: variable names and units (inputs first, output last) and values."""
    payload = {"names": list(names), "units": list(units), "x": x.tolist(), "y": y.tolist()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _model_summary(model: RegressionModel, n_rows: int) -> FittedModelSummary:
    parameters: dict[str, float] = {}
    if isinstance(model, PolynomialRegression):
        assert model.coefficients is not None and model.residual_std is not None
        parameters = {f"coefficient[{i}]": float(c) for i, c in enumerate(model.coefficients)}
        parameters["residual_std (output units)"] = model.residual_std
    elif isinstance(model, GaussianProcessRegression):
        assert model.length_scales is not None and model.signal_std is not None
        assert model.noise_std is not None and model.log_marginal_likelihood is not None
        parameters = {
            f"length_scale[{j + 1}]": float(v) for j, v in enumerate(model.length_scales)
        }
        parameters["signal_std (output units)"] = model.signal_std
        parameters["noise_std (output units)"] = model.noise_std
        parameters["log_marginal_likelihood"] = model.log_marginal_likelihood
    return FittedModelSummary(
        model=model.name, family=model.family, n_rows_fitted=n_rows, parameters=parameters,
        assumptions=list(model.assumptions),
    )


def fit_and_predict(
    *,
    input_names: Sequence[str],
    input_units: Sequence[str],
    inputs: Sequence[Sequence[float]],
    output_name: str,
    output_unit: str,
    outputs: Sequence[float],
    query_points: Sequence[Sequence[float]] = (),
    models: Sequence[str] | None = None,
    test_fraction: float = 0.25,
    interval_level: float = 0.95,
    seed: int = 20261203,
    is_synthetic: bool,
    groups: Sequence[str] | None = None,
    order: Sequence[float] | None = None,
) -> PredictionReport:
    """Run the whole procedure. ``inputs`` is row-major: one sequence per observation.
    ``groups`` (a label per row) or ``order`` (a time value per row) change how the rows
    are split for testing; neither is used as a model input."""
    x = np.asarray(inputs, dtype=float)
    y = np.asarray(outputs, dtype=float)
    names = list(input_names)
    if x.ndim != 2 or y.ndim != 1 or x.shape[0] != y.shape[0]:
        raise PredictiveInputError("every variable needs the same number of values")
    n, d = x.shape
    if d < 1 or d != len(names) or d != len(input_units):
        raise PredictiveInputError("one name and one unit are needed per input variable")
    if len({*names, output_name}) != d + 1:
        raise PredictiveInputError("variable names must be distinct")
    if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
        raise PredictiveInputError("data contain NaN or infinite values")
    if not 0.1 <= test_fraction <= 0.5:
        raise PredictiveInputError("test_fraction must be between 0.1 and 0.5")
    if not 0.5 <= interval_level < 1.0:
        raise PredictiveInputError("interval_level must be in [0.5, 1)")
    candidates_requested = list(models) if models else list(MODEL_NAMES)
    unknown = [name for name in candidates_requested if name not in MODEL_NAMES]
    if unknown:
        raise PredictiveInputError(f"unknown model(s): {unknown}; available: {list(MODEL_NAMES)}")
    if "mean_baseline" not in candidates_requested:
        candidates_requested.insert(0, "mean_baseline")  # the reference is not optional
    queries = np.asarray(query_points, dtype=float).reshape(-1, d) if len(query_points) else (
        np.empty((0, d))
    )
    if not np.all(np.isfinite(queries)):
        raise PredictiveInputError("query points contain NaN or infinite values")

    if n < MIN_ROWS:
        raise InsufficientDataError(
            f"{n} rows: at least {MIN_ROWS} are needed to fit a model and check it on rows it "
            "has not seen. A reliable prediction cannot be made from these data."
        )
    constant = [name for j, name in enumerate(names) if np.ptp(x[:, j]) == 0]
    if constant:
        raise InsufficientDataError(
            f"input(s) {constant} never change in these data, so their effect cannot be "
            "learned. Remove them or add rows where they vary."
        )
    if np.ptp(y) == 0:
        raise InsufficientDataError(
            "the output is identical in every row: nothing can be learned about how it "
            "depends on the inputs."
        )

    warnings: list[str] = []
    plan = split_rows(n, seed, test_fraction, groups=groups, order=order)
    train, test = plan.train, plan.test
    n_test = int(test.size)
    x_train, y_train, x_test, y_test = x[train], y[train], x[test], y[test]
    replicated, test_replicated = _replicates(x, train, test)
    if plan.kind is SplitKind.RANDOM and test_replicated:
        warnings.append(
            f"{test_replicated} of the {n_test} held-out rows have the same input values "
            "as a training row (repeated measurements?). On those rows the test measures "
            "how well replicates agree, not how well a new condition is predicted, so "
            "the error below may be optimistic. If rows belong to samples, batches or "
            "runs, give one group label per row and whole groups will be held out."
        )
    if plan.kind is SplitKind.GROUPED and (plan.n_test_groups or 0) < 3:
        warnings.append(
            f"The held-out rows come from only {plan.n_test_groups} group(s): the test "
            "metrics say little about how much groups differ from one another."
        )
    if any(np.ptp(x_train[:, j]) == 0 for j in range(d)) or np.ptp(y_train) == 0:
        raise InsufficientDataError(
            "after holding out the test rows, a variable no longer varies in the training "
            "rows: there are too few distinct values for a reliable prediction."
        )

    candidates: list[CandidateEvaluation] = []
    squared_errors: dict[str, Array] = {}
    for name in candidates_requested:
        candidate, errors = _cross_validate(name, x_train, y_train, seed, plan.folds)
        candidates.append(candidate)
        if errors is not None:
            squared_errors[name] = errors
    complexity = {name: make_model(name, seed).complexity for name in MODEL_NAMES}
    selected = _select(squared_errors, complexity)
    selection_note = (
        "Simplest model not clearly worse than the best cross-validated one (paired "
        f"one-standard-error rule) on the {train.size} training rows; the {n_test} test rows "
        "played no part. "
    )
    if selected == "mean_baseline":
        selection_note += (
            "No candidate predicts better than the mean of the output: these data do not "
            "show that the inputs predict the output."
        )
        warnings.append(
            "No model beat the mean baseline in cross-validation. The predictions below are "
            "the mean of the output and do not depend on the inputs."
        )
    else:
        selection_note += (
            "It is the best of these candidates for these data, not evidence that its form "
            "is physically correct."
        )

    evaluator = make_model(selected, seed)
    evaluator.fit_arrays(x_train, y_train)
    dist = evaluator.predict_distribution(x_test)
    metrics = regression_metrics(y_test, dist.mean)
    baseline = make_model("mean_baseline", seed)
    baseline.fit_arrays(x_train, y_train)
    baseline_rmse = regression_metrics(y_test, baseline.predict_distribution(x_test).mean)["rmse"]
    assert baseline_rmse is not None and metrics["rmse"] is not None
    coverage = [
        CoveragePoint(nominal=level, observed=interval_coverage(y_test, dist, level))
        for level in COVERAGE_LEVELS
    ]
    test_metrics = HeldOutMetrics(
        n=n_test,
        mae=metrics["mae"] or 0.0, mse=metrics["mse"] or 0.0, rmse=metrics["rmse"],
        r2=metrics["r2"], mean_relative_error=metrics["mean_relative_error"],
        max_abs_error=metrics["max_abs_error"] or 0.0,
        interval_level=interval_level,
        interval_coverage=interval_coverage(y_test, dist, interval_level),
        mean_interval_width=float(np.mean(2.0 * dist.half_width(interval_level))),
        coverage_by_level=coverage,
        calibration_error=float(np.mean([abs(c.nominal - c.observed) for c in coverage])),
        baseline_rmse=baseline_rmse,
        skill_vs_baseline=1.0 - metrics["rmse"] / baseline_rmse if baseline_rmse > 0 else 0.0,
    )
    if selected != "mean_baseline" and test_metrics.skill_vs_baseline <= 0:
        warnings.append(
            "On the held-out rows the selected model was no better than the mean baseline: "
            "treat its predictions as unsupported by these data."
        )
    if n_test < 20:
        warnings.append(
            f"Test metrics come from only {n_test} held-out rows: they are rough estimates, "
            "and observed interval coverage can only take a few distinct values."
        )

    final = make_model(selected, seed)
    final.fit_arrays(x, y)
    if isinstance(final, GaussianProcessRegression):
        at_bounds = final.at_bounds()
        if at_bounds:
            warnings.append(
                f"Gaussian-process hyperparameter(s) {at_bounds} ended on a search bound; "
                "the fit and its intervals are less trustworthy."
            )
    if isinstance(final, PolynomialRegression) and final.residual_std is not None and (
        final.residual_std < 1e-9 * float(np.std(y))
    ):
        warnings.append(
            "Residual variance is numerically zero (noise-free data or exact interpolation): "
            "the intervals have collapsed and say nothing about real measurement scatter."
        )

    domain = ValidityDomain(x, names)
    predictions: list[PointPrediction] = []
    if queries.shape[0]:
        query_dist = final.predict_distribution(queries)
        half = query_dist.half_width(interval_level)
        for i in range(queries.shape[0]):
            risk, notes = domain.assess(queries[i])
            mean = float(query_dist.mean[i])
            predictions.append(PointPrediction(
                inputs={name: float(queries[i, j]) for j, name in enumerate(names)},
                value=mean, unit=output_unit,
                interval_lower=mean - float(half[i]), interval_upper=mean + float(half[i]),
                interval_level=interval_level,
                uncertainty=[
                    UncertaintyEstimate(
                        kind=UncertaintyKind.ALEATORIC, method="estimated_observation_noise",
                        std=float(query_dist.std_noise[i]), unit=output_unit,
                    ),
                    UncertaintyEstimate(
                        kind=UncertaintyKind.EPISTEMIC,
                        method=f"{final.uncertainty_method}:fitted_mean",
                        std=float(query_dist.std_mean[i]), unit=output_unit,
                    ),
                ],
                extrapolation_risk=risk, domain_notes=notes,
            ))
        if any(p.extrapolation_risk is ExtrapolationRisk.EXTRAPOLATION for p in predictions):
            warnings.append(
                "At least one requested point is an extrapolation. Its interval assumes the "
                "model form still holds there, which these data cannot show."
            )

    limitations = [
        "The interval is conditional on the selected model being adequate; uncertainty about "
        "the model form itself (structural uncertainty) is not included.",
        "The test metrics were measured on the model fitted to the training rows; the model "
        "used for the predictions was refitted on all rows by the same procedure.",
        {
            SplitKind.RANDOM:
                "Rows are treated as independent. Repeated measurements of one sample, "
                "batches or time ordering would make the metrics optimistic.",
            SplitKind.GROUPED:
                "Whole groups were held out, so the test metrics describe rows of a group "
                "the model has not seen. The intervals still model row-level scatter only: "
                "with large differences between groups they can be too narrow for a new "
                "group (compare the held-out interval coverage with its stated level).",
            SplitKind.TIME_ORDERED:
                "The latest rows were held out and models were compared by predicting "
                "later rows from earlier rows, so the test metrics describe the next "
                "period only if it resembles the held-out one. Time is not a model input: "
                "a trend over time is not modelled, only exposed as error.",
        }[plan.kind],
        "A statistical association in these data is not a causal effect of the inputs.",
        "Computational result only: it has not been validated experimentally.",
    ]
    if is_synthetic:
        limitations.append("The data were declared synthetic: nothing here describes a real "
                           "material or process.")

    return PredictionReport(
        random_seed=seed,
        data=DataSummary(
            n_rows=n, n_train=int(train.size), n_test=n_test, is_synthetic=is_synthetic,
            split=SplitSummary(
                kind=plan.kind, n_groups=plan.n_groups, n_test_groups=plan.n_test_groups,
                cv_folds=len(plan.folds), replicated_rows=replicated,
                test_rows_with_replicate_in_train=test_replicated,
            ),
            content_sha256=content_hash(
                [*names, output_name], [*input_units, output_unit], x, y
            ),
            inputs=[
                VariableSummary(name=name, unit=unit, minimum=float(x[:, j].min()),
                                maximum=float(x[:, j].max()))
                for j, (name, unit) in enumerate(zip(names, input_units, strict=True))
            ],
            output=VariableSummary(name=output_name, unit=output_unit,
                                   minimum=float(y.min()), maximum=float(y.max())),
        ),
        candidates=candidates,
        selected_model=selected,
        selection_note=selection_note,
        test_metrics=test_metrics,
        final_model=_model_summary(final, n),
        predictions=predictions,
        validity_domain=(
            "Inside the range of every input in the submitted data, and inside their joint "
            "cloud: " + "; ".join(
                f"{name} in [{x[:, j].min():g}, {x[:, j].max():g}] {unit}"
                for j, (name, unit) in enumerate(zip(names, input_units, strict=True))
            ) + "."
        ),
        limitations=limitations,
        warnings=warnings,
    )
