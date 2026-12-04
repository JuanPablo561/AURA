"""Controlled model update: observations recorded against frozen predictions can be
added to the data a dataset's model is fitted to, but only as a *candidate* that is
compared with the current model and that a human approves or rejects.

What "model" means here: the predictive engine refits from data and seed on every run,
so a model version is a data version. Version 1 is the stored dataset alone; each
approved update adds observation rows. Nothing is stored but which rows belong to which
version, with a content hash that is re-checked whenever the version is used.

How a candidate is judged: only on observations that are not in the current version.
The current model never saw them. The candidate predicts each of them from a fit that
left its fold out, so neither model is scored on data it was fitted to.

Not implemented: drift detection over time, automatic proposals, recalibration of
intervals without refitting, and any change to a language model.

Two things block approval. (1) The candidate, refitted with the new observations, fits
the rows it shares with the current version more than RETAINED_FIT_FACTOR times worse
(in-sample residual RMSE): a coarse guard against grossly inconsistent observations,
with a threshold chosen by judgement, not derived. It also refuses a candidate that is
far better on the new points when the old rows carry fine structure the current model
captures and the refit loses; no exclusion helps there, and the owner cannot
override it. (2) A candidate whose
errors on the held-out observations are significantly larger than the current model's
(one-sided Wilcoxon signed-rank test, p < 0.05) cannot be approved. With few
observations that test has little power: a harmful candidate can pass it, which is why
both error figures are shown to the person who decides.
"""

from collections.abc import Sequence

import numpy as np
from scipy import stats

from sis.contracts import (
    ActivationKind,
    ExperimentalDataset,
    ExperimentalResult,
    ModelActivation,
    ModelUpdate,
    ModelUpdateStatus,
    Prediction,
    Provenance,
    UpdateComparison,
    UpdateVerdict,
    VariableRole,
)
from sis.contracts.base import utcnow
from sis.engines.mathematical.units import UnitError, convert
from sis.engines.predictive import engine as predictive
from sis.services.experiments import dataset_hash, split_arguments

Columns = dict[str, list[float]]
Row = tuple[list[float], float]

MIN_NEW_OBSERVATIONS = 5
MAX_FOLDS = 5
SIGNIFICANCE = 0.05
# Coarse guard against gross contamination: the candidate may not fit the rows both
# versions share more than this many times worse than the current model does.
RETAINED_FIT_FACTOR = 2.0


class UpdateRefusedError(ValueError):
    """The request is understood but must not be carried out. ``reason`` is stable."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class TrainingDataChangedError(RuntimeError):
    """The rows of an approved version no longer match the hash approved with it."""


def _specs(dataset: ExperimentalDataset) -> tuple[list[str], list[str], str, str]:
    inputs = [v for v in dataset.variables if v.role is VariableRole.INPUT]
    output = next(v for v in dataset.variables if v.role is VariableRole.OUTPUT)
    return [v.name for v in inputs], [v.unit for v in inputs], output.name, output.unit


def data_version_of(prediction: Prediction) -> int:
    """Data version a stored prediction was fitted to (1 unless it says otherwise)."""
    for constraint in prediction.constraints:
        if constraint.startswith("data_version="):
            return int(constraint.removeprefix("data_version="))
    return 1


def interval_factor_of(prediction: Prediction) -> float:
    """Approved factor a stored prediction's interval was scaled by (1 if none)."""
    for constraint in prediction.constraints:
        if constraint.startswith("interval_factor="):
            return float(constraint.removeprefix("interval_factor="))
    return 1.0


def observation_rows(
    dataset: ExperimentalDataset, predictions: Sequence[Prediction],
    results: Sequence[ExperimentalResult],
) -> dict[str, Row]:
    """Observations usable as data rows, by result id, in the order given. Usable means:
    the prediction belongs to this dataset and still matches its frozen hash, and the
    observation was made after the prediction was frozen. Values are converted to the
    dataset's units."""
    names, units, output_name, output_unit = _specs(dataset)
    by_id = {
        p.id: p for p in predictions
        if p.dataset_ids == [dataset.id] and p.is_intact() and p.frozen_at is not None
    }
    rows: dict[str, Row] = {}
    for result in results:
        prediction = by_id.get(result.prediction_id or "")
        if prediction is None or output_name not in result.observed:
            continue
        assert prediction.frozen_at is not None
        if result.observed_at < prediction.frozen_at or set(prediction.inputs) != set(names):
            continue
        observed = result.observed[output_name]
        try:
            x = [convert(prediction.inputs[n].value, prediction.inputs[n].unit, u)
                 for n, u in zip(names, units, strict=True)]
            y = convert(observed.value, observed.unit, output_unit)
        except UnitError:
            continue
        rows[result.id] = (x, y)
    return rows


def _table(dataset: ExperimentalDataset, columns: Columns, extra: Sequence[Row]) -> tuple[
    list[list[float]], list[float]
]:
    names, _, output_name, _ = _specs(dataset)
    x = [[columns[name][i] for name in names] for i in range(dataset.n_rows)]
    y = list(columns[output_name])
    return [*x, *(row[0] for row in extra)], [*y, *(row[1] for row in extra)]


def training_hash(dataset: ExperimentalDataset, columns: Columns, extra: Sequence[Row]) -> str:
    """Same hash as the dataset's own when there are no extra rows."""
    names, units, output_name, output_unit = _specs(dataset)
    x, y = _table(dataset, columns, extra)
    return dataset_hash(dataset, columns, predictive.content_hash(
        [*names, output_name], [*units, output_unit], np.asarray(x, dtype=float),
        np.asarray(y, dtype=float),
    ))


def version_rows(
    dataset: ExperimentalDataset, columns: Columns, update: ModelUpdate | None,
    available: dict[str, Row],
) -> list[Row]:
    """The observation rows of an approved version (none for version 1), checked against
    the hash recorded when it was approved."""
    if update is None:
        return []
    missing = [i for i in update.result_ids if i not in available]
    if missing:
        raise TrainingDataChangedError(
            f"{len(missing)} observation(s) of data version {update.model_version} are "
            "missing or no longer usable"
        )
    rows = [available[i] for i in update.result_ids]
    if training_hash(dataset, columns, rows) != update.training_sha256:
        raise TrainingDataChangedError(
            f"the data of version {update.model_version} no longer match the approved hash"
        )
    return rows


def _predict(
    dataset: ExperimentalDataset, columns: Columns, extra: Sequence[Row],
    queries: Sequence[list[float]], seed: int, interval_level: float,
) -> list[predictive.PointPrediction]:
    names, units, output_name, output_unit = _specs(dataset)
    x, y = _table(dataset, columns, extra)
    report = predictive.fit_and_predict(
        input_names=names, input_units=units, inputs=x, output_name=output_name,
        output_unit=output_unit, outputs=y, query_points=queries, seed=seed,
        interval_level=interval_level, is_synthetic=dataset.is_synthetic,
        **split_arguments(dataset, columns, len(extra)),
    )
    return report.predictions


def _compare(
    observed: np.ndarray, current: Sequence[predictive.PointPrediction],
    candidate: Sequence[predictive.PointPrediction], folds: int, unit: str, level: float,
    retained: tuple[int, float, float],
) -> UpdateComparison:
    def errors(points: Sequence[predictive.PointPrediction]) -> np.ndarray:
        return np.asarray(np.array([p.value for p in points]) - observed, dtype=float)

    def coverage(points: Sequence[predictive.PointPrediction]) -> float:
        return float(np.mean([
            p.interval_lower <= value <= p.interval_upper
            for p, value in zip(points, observed, strict=True)
        ]))

    e_current, e_candidate = errors(current), errors(candidate)
    rmse_current = float(np.sqrt(np.mean(e_current**2)))
    rmse_candidate = float(np.sqrt(np.mean(e_candidate**2)))
    gain = np.abs(e_current) - np.abs(e_candidate)
    p_value = p_worse = None
    if np.any(gain != 0):
        p_value = float(stats.wilcoxon(gain, alternative="greater").pvalue)
        p_worse = float(stats.wilcoxon(gain, alternative="less").pvalue)
    n = len(observed)
    retained_n, retained_current, retained_candidate = retained
    if retained_candidate > max(RETAINED_FIT_FACTOR * retained_current, 1e-12):
        verdict = UpdateVerdict.CANDIDATE_WORSE
        message = (
            f"Refitted with the new observations, the model fits the {retained_n} rows "
            f"it already had more than {RETAINED_FIT_FACTOR:g} times worse than before. "
            "The new observations look inconsistent with the accepted data; the "
            "candidate cannot be approved. Check them, or exclude the faulty ones."
        )
    elif p_worse is not None and p_worse < SIGNIFICANCE:
        verdict = UpdateVerdict.CANDIDATE_WORSE
        message = (
            f"On {n} held-out observation(s) the candidate's errors are larger than the "
            f"current model's (p = {p_worse:.3g}). It cannot be approved; check the new "
            "observations."
        )
    elif p_value is not None and p_value < SIGNIFICANCE:
        verdict = UpdateVerdict.IMPROVEMENT_SUPPORTED
        message = (
            f"On {n} held-out observation(s) the candidate's errors are smaller "
            f"(p = {p_value:.3g}). This holds for these points only."
        )
    else:
        verdict = UpdateVerdict.NO_CLEAR_DIFFERENCE
        message = (
            f"On {n} held-out observation(s) the candidate's RMSE is "
            f"{'lower' if rmse_candidate < rmse_current else 'not lower'} than the current "
            "model's, and the difference is not distinguishable from chance. Approving it "
            "adds data; it is not shown to improve predictions."
        )
    return UpdateComparison(
        n_held_out=n, folds=folds, unit=unit,
        current_rmse=rmse_current, candidate_rmse=rmse_candidate,
        current_mae=float(np.mean(np.abs(e_current))),
        candidate_mae=float(np.mean(np.abs(e_candidate))),
        interval_level=level, current_interval_coverage=coverage(current),
        candidate_interval_coverage=coverage(candidate), p_value=p_value,
        retained_n=retained_n, retained_rmse_current=retained_current,
        retained_rmse_candidate=retained_candidate, verdict=verdict, message=message,
    )


def propose(
    dataset: ExperimentalDataset, columns: Columns, *, active_version: int,
    active_update: ModelUpdate | None, predictions: Sequence[Prediction],
    results: Sequence[ExperimentalResult], exclude: Sequence[str] = (), seed: int,
    interval_level: float = 0.95, proposed_by: str,
) -> ModelUpdate:
    """Build and evaluate a candidate: the active version's rows plus every usable
    observation not yet in it, minus ``exclude``. Raises UpdateRefusedError when there
    are fewer than MIN_NEW_OBSERVATIONS new observations, and the engine's own errors."""
    available = observation_rows(dataset, predictions, results)
    base_rows = version_rows(dataset, columns, active_update, available)
    base_ids = list(active_update.result_ids) if active_update else []
    excluded = set(exclude)
    kept_ids = [i for i in base_ids if i not in excluded]
    new_ids = [i for i in available if i not in base_ids and i not in excluded]
    if len(new_ids) < MIN_NEW_OBSERVATIONS:
        raise UpdateRefusedError(
            "insufficient_observations",
            f"{len(new_ids)} usable observation(s) are not yet in the current data "
            f"version; at least {MIN_NEW_OBSERVATIONS} are needed to compare a candidate "
            "with the current model. Observations dated before their prediction, or "
            "recorded against an altered prediction, are not usable.",
        )
    kept_rows = [available[i] for i in kept_ids]
    new_rows = [available[i] for i in new_ids]
    queries = [row[0] for row in new_rows]
    observed = np.array([row[1] for row in new_rows])
    # Rows both versions contain: the stored table and the kept observations.
    retained_x, retained_y = _table(dataset, columns, kept_rows)
    both = _predict(dataset, columns, base_rows, [*queries, *retained_x], seed, interval_level)
    current, current_retained = both[:len(queries)], both[len(queries):]

    n_folds = min(MAX_FOLDS, len(new_rows))
    order = np.random.default_rng(seed).permutation(len(new_rows))
    candidate: list[predictive.PointPrediction | None] = [None] * len(new_rows)
    for fold in np.array_split(order, n_folds):
        held = {int(i) for i in fold}
        train = [*kept_rows, *(r for i, r in enumerate(new_rows) if i not in held)]
        points = _predict(
            dataset, columns, train, [queries[i] for i in sorted(held)], seed, interval_level
        )
        for index, point in zip(sorted(held), points, strict=True):
            candidate[index] = point
    scored = [p for p in candidate if p is not None]
    assert len(scored) == len(new_rows)

    result_ids = [*kept_ids, *new_ids]
    all_rows = [*kept_rows, *new_rows]
    refit_retained = _predict(dataset, columns, all_rows, retained_x, seed, interval_level)

    def fit_rmse(points: Sequence[predictive.PointPrediction]) -> float:
        residuals = np.array([p.value for p in points]) - np.array(retained_y)
        return float(np.sqrt(np.mean(residuals**2)))
    return ModelUpdate(
        project_id=dataset.project_id, dataset_id=dataset.id, base_version=active_version,
        base_training_sha256=training_hash(dataset, columns, base_rows),
        result_ids=result_ids, new_result_ids=new_ids,
        excluded_result_ids=sorted(excluded & (set(available) | set(base_ids))),
        n_rows_before=dataset.n_rows + len(base_rows),
        n_rows_after=dataset.n_rows + len(all_rows),
        training_sha256=training_hash(dataset, columns, all_rows),
        comparison=_compare(
            observed, current, scored, n_folds, _specs(dataset)[3], interval_level,
            (len(retained_y), fit_rmse(current_retained), fit_rmse(refit_retained)),
        ),
        random_seed=seed, proposed_by=proposed_by,
        provenance=Provenance(
            source="model_update", created_by=proposed_by, method="held_out_observations_cv",
            is_synthetic=dataset.is_synthetic,
        ),
    )


def decide(
    update: ModelUpdate, *, approve: bool, reason: str, decided_by: str, active_version: int,
    next_version: int,
) -> tuple[ModelUpdate, ModelActivation | None]:
    """Record a human decision. Approval makes the candidate the active version."""
    if update.status is not ModelUpdateStatus.CANDIDATE:
        raise UpdateRefusedError("already_decided", f"This update is already {update.status}.")
    if not approve:
        return update.model_copy(update={
            "status": ModelUpdateStatus.REJECTED, "decided_by": decided_by,
            "decided_at": utcnow(), "decision_reason": reason, "updated_at": utcnow(),
            "version": update.version + 1,
        }), None
    if active_version != update.base_version:
        raise UpdateRefusedError(
            "stale",
            f"The active data version changed from {update.base_version} to "
            f"{active_version} since this candidate was evaluated. Reject it and propose "
            "a new one.",
        )
    if update.comparison.verdict is UpdateVerdict.CANDIDATE_WORSE:
        raise UpdateRefusedError(
            "candidate_worse",
            "The candidate did worse than the current model on held-out observations "
            "and cannot be approved.",
        )
    approved = update.model_copy(update={
        "status": ModelUpdateStatus.APPROVED, "model_version": next_version,
        "decided_by": decided_by, "decided_at": utcnow(), "decision_reason": reason,
        "updated_at": utcnow(), "version": update.version + 1,
    })
    return approved, activation(
        approved, model_version=next_version, update_id=approved.id,
        kind=ActivationKind.APPROVAL, by=decided_by, reason=reason,
    )


def activation(
    source: ModelUpdate | ExperimentalDataset, *, model_version: int, update_id: str | None,
    kind: ActivationKind, by: str, reason: str,
) -> ModelActivation:
    dataset_id = source.dataset_id if isinstance(source, ModelUpdate) else source.id
    return ModelActivation(
        project_id=source.project_id, dataset_id=dataset_id, model_version=model_version,
        update_id=update_id, kind=kind, activated_by=by, reason=reason,
        provenance=Provenance(source="model_update", created_by=by,
                              is_synthetic=source.provenance.is_synthetic),
    )
