"""Experimental learning, first step: stored datasets, predictions frozen before any
observation, and their comparison with observed results.

What this is: a registry and an honest scoreboard. Predictions are made by the predictive
engine from a stored table, frozen (content hash) at creation, and later compared with
values a researcher records. The assessment reports error, bias and how often observed
values fell inside the stated intervals.

What this is not: training. Nothing here changes a model; this module only says when the
evidence suggests a change is needed. Refitting on new observations, with approval and
rollback, lives in ``sis.services.model_updates``.
"""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from pydantic import Field
from scipy import stats

from sis.contracts import (
    ExperimentalDataset,
    ExperimentalResult,
    ModelEvaluation,
    Prediction,
    PredictionKind,
    Provenance,
    Quantity,
    RowRelation,
    SISModel,
    UncertaintyEstimate,
    UncertaintyKind,
    VariableRole,
    VariableSpec,
)
from sis.contracts.base import utcnow
from sis.engines.mathematical.units import convert
from sis.engines.predictive import engine as predictive

Columns = dict[str, list[float]]
MIN_OBSERVATIONS_FOR_CALIBRATION_TEST = 10


class DatasetInputError(ValueError):
    pass


# ---- datasets ---------------------------------------------------------------------------


GROUP_VARIABLE, TIME_VARIABLE = "group", "time_order"


def sealed_hash(
    numbers_sha256: str, relation: RowRelation, split_values: Sequence[float] | None,
    group_labels: Sequence[str] | None,
) -> str:
    """Content hash of a table. For independent rows it is the hash of the numbers, as it
    always was; otherwise it also covers how the rows are related, because that changes
    every result computed from them."""
    if relation is RowRelation.INDEPENDENT:
        return numbers_sha256
    payload = {"numbers": numbers_sha256, "relation": relation.value,
               "split": list(split_values or []), "labels": list(group_labels or [])}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def dataset_hash(dataset: ExperimentalDataset, columns: Columns, numbers_sha256: str) -> str:
    """``sealed_hash`` for a stored dataset whose numbers (possibly with approved
    observation rows) hash to ``numbers_sha256``."""
    split = columns[dataset.split_variable] if dataset.split_variable else None
    return sealed_hash(numbers_sha256, dataset.row_relation, split, dataset.group_labels)


def split_arguments(
    dataset: ExperimentalDataset, columns: Columns, n_extra: int = 0
) -> dict[str, Any]:
    """``groups`` / ``order`` for the predictive engine, for the dataset's rows followed
    by ``n_extra`` approved observation rows. An observation was made on its own, after
    the table: it is a group of its own, and later than every row before it."""
    if dataset.split_variable is None:
        return {}
    values = columns[dataset.split_variable]
    if dataset.row_relation is RowRelation.GROUPED:
        # Codes are digits only, so "obs-..." cannot collide with one.
        return {"groups": [*(str(int(code)) for code in values),
                           *(f"obs-{i}" for i in range(n_extra))]}
    latest = max(values)
    return {"order": [*values, *(latest + 1 + i for i in range(n_extra))]}


def build_dataset(
    *, project_id: str, name: str, inputs: Sequence[tuple[str, str, Sequence[float]]],
    output: tuple[str, str, Sequence[float]], is_synthetic: bool, license: str | None,
    created_by: str, notes: str = "", groups: Sequence[str] | None = None,
    order: Sequence[float] | None = None,
) -> tuple[ExperimentalDataset, Columns]:
    """Validate a table (name, unit, values per variable) and describe it as a contract.
    ``groups`` (a label per row) or ``order`` (a time value per row) record that the rows
    are not independent; they are stored as a metadata variable, never as an input."""
    variables = [*inputs, output]
    names = [variable[0] for variable in variables]
    if len(set(names)) != len(names):
        raise DatasetInputError("variable names must be distinct")
    n_rows = len(output[2])
    if n_rows < 1 or any(len(variable[2]) != n_rows for variable in variables):
        raise DatasetInputError("every variable needs the same number of values")
    table = np.asarray([variable[2] for variable in variables], dtype=float)
    if not np.all(np.isfinite(table)):
        raise DatasetInputError("data contain NaN or infinite values")
    units = [variable[1] for variable in variables]
    relation, split_name, split_values, labels = RowRelation.INDEPENDENT, None, None, None
    if groups is not None and order is not None:
        raise DatasetInputError("give group labels or a time order, not both")
    if groups is not None:
        if len(groups) != n_rows:
            raise DatasetInputError("one group label per row is needed")
        labels = list(dict.fromkeys(groups))  # distinct, in order of first appearance
        code = {label: float(index) for index, label in enumerate(labels)}
        relation, split_name = RowRelation.GROUPED, GROUP_VARIABLE
        split_values = [code[label] for label in groups]
    elif order is not None:
        if len(order) != n_rows or not np.all(np.isfinite(np.asarray(order, dtype=float))):
            raise DatasetInputError("one finite time value per row is needed")
        relation, split_name = RowRelation.TIME_ORDERED, TIME_VARIABLE
        split_values = [float(value) for value in order]
    if split_name in names:
        raise DatasetInputError(
            f"a variable is already called '{split_name}', the name used to store how "
            "the rows are related: rename that variable"
        )
    digest = sealed_hash(
        predictive.content_hash(names, units, table[:-1].T, table[-1]),
        relation, split_values, labels,
    )
    dataset = ExperimentalDataset(
        project_id=project_id, name=name,
        variables=[
            *(VariableSpec(
                name=variable_name, unit=unit,
                role=VariableRole.OUTPUT if index == len(variables) - 1 else VariableRole.INPUT,
            ) for index, (variable_name, unit, _) in enumerate(variables)),
            *([VariableSpec(name=split_name, unit="dimensionless",
                            role=VariableRole.METADATA)] if split_name else []),
        ],
        row_relation=relation, split_variable=split_name, group_labels=labels,
        n_rows=n_rows, is_synthetic=is_synthetic, content_sha256=digest, license=license,
        provenance=Provenance(
            source="user_upload", created_by=created_by, method=notes or None,
            is_synthetic=is_synthetic,
        ),
    )
    columns = {variable[0]: [float(v) for v in variable[2]] for variable in variables}
    if split_name is not None and split_values is not None:
        columns[split_name] = split_values
    return dataset, columns


# ---- predictions ------------------------------------------------------------------------


class StoredRun(SISModel):
    report: predictive.PredictionReport
    evaluation: ModelEvaluation
    predictions: list[Prediction]


def predict_from_dataset(
    dataset: ExperimentalDataset, columns: Columns, *,
    query_points: Sequence[dict[str, float]], models: Sequence[str] | None,
    test_fraction: float, interval_level: float, seed: int, question: str, created_by: str,
    extra_rows: Sequence[tuple[list[float], float]] = (), data_version: int = 1,
    training_sha256: str | None = None, interval_factor: float = 1.0,
    calibration_id: str | None = None,
) -> StoredRun:
    """Run the predictive engine on a stored table and return one frozen ``Prediction``
    per requested point. Raises the engine's errors unchanged.

    ``extra_rows`` (inputs, output) are the observation rows of the approved data version
    ``data_version``; ``training_sha256`` is the hash approved with it.
    ``interval_factor`` is an approved calibration (``calibration_id``): the stored
    interval is the model's own, widened or narrowed about the same centre. The
    model's standard deviations are stored unchanged."""
    input_specs = [v for v in dataset.variables if v.role is VariableRole.INPUT]
    output_spec = next(v for v in dataset.variables if v.role is VariableRole.OUTPUT)
    names = [v.name for v in input_specs]
    for index, point in enumerate(query_points):
        if set(point) != set(names):
            raise predictive.PredictiveInputError(
                f"query_points[{index}] must give exactly one value for each of {names}"
            )
    n_rows = dataset.n_rows
    report = predictive.fit_and_predict(
        input_names=names, input_units=[v.unit for v in input_specs],
        inputs=[*([columns[name][i] for name in names] for i in range(n_rows)),
                *(row[0] for row in extra_rows)],
        output_name=output_spec.name, output_unit=output_spec.unit,
        outputs=[*columns[output_spec.name], *(row[1] for row in extra_rows)],
        query_points=[[point[name] for name in names] for point in query_points],
        models=models, test_fraction=test_fraction, interval_level=interval_level, seed=seed,
        is_synthetic=dataset.is_synthetic,
        **split_arguments(dataset, columns, len(extra_rows)),
    )
    expected = dataset.content_sha256 if data_version == 1 else training_sha256
    data_sha256 = dataset_hash(dataset, columns, report.data.content_sha256)
    if data_sha256 != expected:
        raise RuntimeError("stored data no longer match their content hash")
    model_version = report.engine_version + (
        "" if data_version == 1 else f"+data.v{data_version}"
    )
    provenance = Provenance(
        source="predictive_engine", created_by=created_by, method=report.selected_model,
        is_synthetic=dataset.is_synthetic,
    )
    metrics = report.test_metrics
    evaluation = ModelEvaluation(
        model_id=report.selected_model, model_version=model_version,
        dataset_id=dataset.id, split="test", n_samples=metrics.n,
        metrics={
            "mae": metrics.mae, "mse": metrics.mse, "rmse": metrics.rmse,
            **({"r2": metrics.r2} if metrics.r2 is not None else {}),
            "interval_level": metrics.interval_level,
            "interval_coverage": metrics.interval_coverage,
            "baseline_rmse": metrics.baseline_rmse,
            "skill_vs_baseline": metrics.skill_vs_baseline,
        },
        baseline_model_id="mean_baseline", random_seed=seed, notes=list(report.warnings),
        provenance=provenance,
    )
    units = {v.name: v.unit for v in input_specs}
    scaled = interval_factor != 1.0

    def bounds(point: predictive.PointPrediction) -> tuple[float, float]:
        half = interval_factor * (point.interval_upper - point.interval_lower) / 2
        return point.value - half, point.value + half

    if scaled:
        report = report.model_copy(update={"warnings": [
            *report.warnings,
            f"The stored predictions carry intervals scaled by {interval_factor:.4g} "
            "(approved interval calibration); the intervals in this report are the "
            "model's own.",
        ]})
    predictions = [
        Prediction(
            project_id=dataset.project_id,
            question=question or f"Value of {output_spec.name} at the given inputs",
            kind=PredictionKind.QUANTITATIVE,
            inputs={n: Quantity(value=v, unit=units[n]) for n, v in point.inputs.items()},
            output_variables=[output_spec.name],
            model_id=report.selected_model, model_version=model_version,
            dataset_ids=[dataset.id],
            central={output_spec.name: Quantity(value=point.value, unit=point.unit)},
            uncertainty={output_spec.name: [
                *point.uncertainty,
                UncertaintyEstimate(
                    kind=UncertaintyKind.MODEL,
                    method="prediction_interval_conformal_scaled" if scaled
                    else "prediction_interval",
                    interval_lower=bounds(point)[0], interval_upper=bounds(point)[1],
                    interval_level=point.interval_level, unit=point.unit,
                ),
            ]},
            assumptions=list(report.final_model.assumptions),
            constraints=[f"random_seed={seed}", f"test_fraction={test_fraction}",
                         f"dataset_sha256={dataset.content_sha256}",
                         *([] if data_version == 1 else [
                             f"data_version={data_version}",
                             f"training_sha256={data_sha256}"]),
                         *([f"interval_factor={interval_factor!r}",
                            f"interval_calibration_id={calibration_id}"] if scaled else [])],
            validity_domain=report.validity_domain,
            extrapolation_risk=point.extrapolation_risk,
            limitations=[
                *report.limitations, *point.domain_notes,
                *(["The interval was rescaled from past errors of this model; that "
                   "assumes future errors resemble them."] if scaled else []),
            ],
            provenance=provenance,
        ).freeze()
        for point in report.predictions
    ]
    return StoredRun(report=report, evaluation=evaluation, predictions=predictions)


# ---- observations -----------------------------------------------------------------------


class Comparison(SISModel):
    """Predicted against observed, in the unit of the prediction."""

    prediction_id: str
    variable: str
    unit: str
    predicted: float
    observed: float
    error: float = Field(description="predicted - observed")
    relative_error: float | None = Field(description="|error| / |observed|; None at zero.")
    interval_lower: float | None
    interval_upper: float | None
    interval_level: float | None
    inside_interval: bool | None
    retrospective: bool = Field(
        description="The observation is dated before the prediction was frozen, so it "
                    "cannot count as a test of the prediction."
    )


def _interval(prediction: Prediction, variable: str) -> UncertaintyEstimate | None:
    return next(
        (u for u in prediction.uncertainty.get(variable, []) if u.interval_lower is not None),
        None,
    )


def make_result(
    prediction: Prediction, *, value: float, unit: str, observed_at: datetime | None,
    authorized_by: str,
) -> ExperimentalResult:
    variable = prediction.output_variables[0]
    convert(value, unit, prediction.central[variable].unit)  # raises UnitError if not comparable
    now = utcnow()
    if observed_at is None:
        observed_at = now
    elif observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=UTC)  # a time without zone is read as UTC
    if observed_at > now + timedelta(minutes=5):
        raise DatasetInputError("observed_at is in the future")
    return ExperimentalResult(
        project_id=prediction.project_id, prediction_id=prediction.id,
        dataset_id=prediction.dataset_ids[0] if prediction.dataset_ids else None,
        observed={variable: Quantity(value=value, unit=unit)},
        observed_at=observed_at, authorized_by=authorized_by,
        provenance=Provenance(
            source="user_entry", created_by=authorized_by,
            is_synthetic=prediction.provenance.is_synthetic,
        ),
    )


def compare(prediction: Prediction, result: ExperimentalResult) -> Comparison:
    variable = prediction.output_variables[0]
    central = prediction.central[variable]
    observed = convert(result.observed[variable].value, result.observed[variable].unit,
                       central.unit)
    interval = _interval(prediction, variable)
    inside = None
    if interval is not None and interval.interval_lower is not None and (
        interval.interval_upper is not None
    ):
        inside = interval.interval_lower <= observed <= interval.interval_upper
    error = central.value - observed
    assert prediction.frozen_at is not None
    return Comparison(
        prediction_id=prediction.id, variable=variable, unit=central.unit,
        predicted=central.value, observed=observed, error=error,
        relative_error=abs(error) / abs(observed) if observed != 0 else None,
        interval_lower=interval.interval_lower if interval else None,
        interval_upper=interval.interval_upper if interval else None,
        interval_level=interval.interval_level if interval else None,
        inside_interval=inside,
        retrospective=result.observed_at < prediction.frozen_at,
    )


class Assessment(SISModel):
    scope: str = (
        "Stored predictions against observations recorded after each prediction was "
        "frozen. Describes past performance on these points only; it does not change "
        "any model."
    )
    n_predictions: int
    n_compared: int = Field(description="Observations used below.")
    n_retrospective_excluded: int
    n_tampered_excluded: int = Field(
        description="Predictions whose stored content no longer matches its frozen hash."
    )
    mae: float | None
    rmse: float | None
    bias: float | None = Field(description="Mean of predicted - observed.")
    interval_coverage: float | None
    nominal_coverage: float | None
    coverage_p_value: float | None = Field(
        description="One-sided exact binomial test that coverage is below nominal; only "
                    f"computed from {MIN_OBSERVATIONS_FOR_CALIBRATION_TEST} observations."
    )
    recalibration_suggested: bool
    message: str


def assess(
    predictions: Sequence[Prediction], results: Sequence[ExperimentalResult]
) -> Assessment:
    by_id = {p.id: p for p in predictions}
    tampered = {p.id for p in predictions if not p.is_intact()}
    comparisons = [
        compare(by_id[r.prediction_id], r)
        for r in results
        if r.prediction_id in by_id and r.prediction_id not in tampered
    ]
    valid = [c for c in comparisons if not c.retrospective]
    counts = {
        "n_predictions": len(predictions), "n_compared": len(valid),
        "n_retrospective_excluded": len(comparisons) - len(valid),
        "n_tampered_excluded": len(tampered),
    }
    if not valid:
        return Assessment(
            **counts, mae=None, rmse=None, bias=None, interval_coverage=None,
            nominal_coverage=None, coverage_p_value=None, recalibration_suggested=False,
            message="No observation recorded after a prediction was frozen yet: there is "
                    "nothing to assess.",
        )
    errors = np.array([c.error for c in valid])
    with_interval = [c for c in valid if c.inside_interval is not None]
    coverage = nominal = p_value = None
    suggested = False
    if with_interval:
        inside = sum(bool(c.inside_interval) for c in with_interval)
        coverage = inside / len(with_interval)
        levels = {c.interval_level for c in with_interval}
        if len(levels) == 1:
            nominal = levels.pop()
            if nominal is not None and len(with_interval) >= MIN_OBSERVATIONS_FOR_CALIBRATION_TEST:
                p_value = float(stats.binomtest(
                    inside, len(with_interval), nominal, alternative="less"
                ).pvalue)
                suggested = p_value < 0.05
    if suggested:
        message = (
            "Observed values fall outside the stated intervals more often than the "
            "intervals allow (p < 0.05): the model or its uncertainty needs revising "
            "before these predictions are relied on."
        )
    elif p_value is None:
        message = (
            f"{len(valid)} observation(s): too few (or mixed interval levels) to test "
            "whether the intervals are honest. The figures are descriptive only."
        )
    else:
        message = (
            "Observed coverage is compatible with the stated interval level on these "
            "points. This is not proof of validity elsewhere."
        )
    return Assessment(
        **counts, mae=float(np.mean(np.abs(errors))),
        rmse=float(np.sqrt(np.mean(errors**2))), bias=float(np.mean(errors)),
        interval_coverage=coverage, nominal_coverage=nominal, coverage_p_value=p_value,
        recalibration_suggested=suggested, message=message,
    )
