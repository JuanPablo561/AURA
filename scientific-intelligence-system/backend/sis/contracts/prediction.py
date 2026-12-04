"""Datasets, results, predictions, models, evaluations, uncertainty, simulations, validation."""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from sis.contracts.base import (
    Entity,
    Quantity,
    SISModel,
    TaskStatus,
    UncertaintyKind,
    ValidationKind,
    ValidationStatus,
    utcnow,
)


class VariableRole(StrEnum):
    INPUT = "input"
    OUTPUT = "output"
    METADATA = "metadata"


class VariableSpec(SISModel):
    name: str
    unit: str = Field(description="Unit string; use 'dimensionless' when applicable.")
    role: VariableRole
    description: str = ""


class RowRelation(StrEnum):
    """How the rows of a table relate; it decides how a model fitted to it is tested."""

    INDEPENDENT = "independent"
    GROUPED = "grouped"
    TIME_ORDERED = "time_ordered"


class ExperimentalDataset(Entity):
    project_id: str
    name: str
    variables: list[VariableSpec] = Field(min_length=1)
    n_rows: int = Field(ge=0)
    is_synthetic: bool = Field(description="Mandatory: synthetic data must be labelled as such.")
    content_sha256: str = Field(
        description="Hash of names, units and values; for rows that are not independent "
                    "it also covers the relation, the split variable and the group labels."
    )
    license: str | None = None
    row_relation: RowRelation = RowRelation.INDEPENDENT
    split_variable: str | None = Field(
        default=None,
        description="Metadata variable holding, per row, the group code (an index into "
                    "group_labels) or the time value. Never a model input.",
    )
    group_labels: list[str] | None = None

    @model_validator(mode="after")
    def _synthetic_flag_consistent(self) -> "ExperimentalDataset":
        if self.is_synthetic != self.provenance.is_synthetic:
            raise ValueError("is_synthetic must match provenance.is_synthetic")
        return self

    @model_validator(mode="after")
    def _row_relation_consistent(self) -> "ExperimentalDataset":
        metadata = {v.name for v in self.variables if v.role is VariableRole.METADATA}
        if self.row_relation is RowRelation.INDEPENDENT:
            if self.split_variable is not None or self.group_labels is not None:
                raise ValueError("independent rows take no split variable or group labels")
        elif self.split_variable not in metadata:
            raise ValueError("split_variable must name a metadata variable")
        if (self.row_relation is RowRelation.GROUPED) != (self.group_labels is not None):
            raise ValueError("group_labels are given for grouped rows, and only for them")
        return self


class ExperimentalResult(Entity):
    project_id: str
    prediction_id: str | None = None
    dataset_id: str | None = None
    observed: dict[str, Quantity]
    observed_at: datetime
    authorized_by: str = Field(description="Human who authorised using this result for learning.")


class UncertaintyEstimate(SISModel):
    """Uncertainty must come from a named, reproducible method, never from an LLM guess."""

    kind: UncertaintyKind
    method: str = Field(min_length=1, description="e.g. 'gp_posterior', 'bootstrap', 'covariance'.")
    std: float | None = Field(default=None, ge=0)
    interval_lower: float | None = None
    interval_upper: float | None = None
    interval_level: float | None = Field(default=None, gt=0, lt=1)
    unit: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "UncertaintyEstimate":
        has_interval = self.interval_lower is not None or self.interval_upper is not None
        if has_interval:
            if self.interval_lower is None or self.interval_upper is None:
                raise ValueError("an interval needs both bounds")
            if self.interval_level is None:
                raise ValueError("an interval needs its coverage level")
            if self.interval_lower > self.interval_upper:
                raise ValueError("interval_lower must not exceed interval_upper")
        elif self.std is None:
            raise ValueError("provide std or an interval; otherwise omit the estimate")
        return self


class PredictionKind(StrEnum):
    QUANTITATIVE = "quantitative"
    QUALITATIVE = "qualitative"  # justified hypothesis, no invented numbers


class ExtrapolationRisk(StrEnum):
    IN_DOMAIN = "in_domain"
    BORDERLINE = "borderline"
    EXTRAPOLATION = "extrapolation"
    NOT_ASSESSED = "not_assessed"


class Prediction(Entity):
    project_id: str
    question: str
    kind: PredictionKind
    inputs: dict[str, Quantity] = Field(default_factory=dict)
    output_variables: list[str] = Field(min_length=1)
    model_id: str | None = None
    model_version: str | None = None
    dataset_ids: list[str] = Field(default_factory=list)
    central: dict[str, Quantity] = Field(default_factory=dict)
    qualitative_statement: str | None = None
    alternative_scenarios: list[str] = Field(default_factory=list)
    uncertainty: dict[str, list[UncertaintyEstimate]] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    validity_domain: str = ""
    extrapolation_risk: ExtrapolationRisk = ExtrapolationRisk.NOT_ASSESSED
    limitations: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING
    generated_at: datetime = Field(default_factory=utcnow)
    frozen_at: datetime | None = None
    frozen_sha256: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "Prediction":
        if self.kind is PredictionKind.QUANTITATIVE:
            if not self.central:
                raise ValueError("a quantitative prediction needs central values")
            if not (self.model_id and self.model_version):
                raise ValueError("a quantitative prediction must name its model and version")
        else:
            if self.central or self.uncertainty:
                raise ValueError("a qualitative prediction must not carry numeric values")
            if not self.qualitative_statement:
                raise ValueError("a qualitative prediction needs a statement")
        return self

    def content_hash(self) -> str:
        payload = self.model_dump(
            mode="json", exclude={"frozen_at", "frozen_sha256", "updated_at", "validation_status"}
        )
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def freeze(self) -> "Prediction":
        """Return a frozen copy. Must be done before any observed result is received."""
        if self.frozen_at is not None:
            raise ValueError("prediction is already frozen")
        return self.model_copy(update={"frozen_at": utcnow(), "frozen_sha256": self.content_hash()})

    def is_intact(self) -> bool:
        return self.frozen_sha256 is not None and self.frozen_sha256 == self.content_hash()


class PredictiveModel(Entity):
    """Registry descriptor of a predictive model (not the executable model itself)."""

    name: str
    family: str = Field(description="e.g. 'linear_regression', 'gaussian_process', 'mechanistic'.")
    model_version: str
    input_variables: list[VariableSpec]
    output_variables: list[VariableSpec]
    training_dataset_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validity_domain: str = ""
    approved: bool = False


class ModelEvaluation(Entity):
    model_id: str
    model_version: str
    dataset_id: str
    split: str = Field(description="'validation' or 'test'. Test data is never used for tuning.")
    n_samples: int = Field(ge=1)
    metrics: dict[str, float]
    baseline_model_id: str | None = None
    random_seed: int | None = None
    notes: list[str] = Field(default_factory=list)


class ModelUpdateStatus(StrEnum):
    CANDIDATE = "candidate"
    APPROVED = "approved"
    REJECTED = "rejected"


class UpdateVerdict(StrEnum):
    IMPROVEMENT_SUPPORTED = "improvement_supported"
    NO_CLEAR_DIFFERENCE = "no_clear_difference"
    CANDIDATE_WORSE = "candidate_worse"


class UpdateComparison(SISModel):
    """Current model against the candidate on observations neither was fitted to: the
    current model never saw them; the candidate predicts each one from a fit that left
    its fold out."""

    n_held_out: int = Field(ge=1)
    folds: int = Field(ge=2)
    unit: str
    current_rmse: float
    candidate_rmse: float
    current_mae: float
    candidate_mae: float
    interval_level: float
    current_interval_coverage: float
    candidate_interval_coverage: float
    p_value: float | None = Field(
        description="One-sided Wilcoxon signed-rank test that the candidate's absolute "
                    "errors are smaller; None when all paired differences are zero. The "
                    "verdict 'candidate_worse' uses the same test in the other direction."
    )
    retained_n: int = Field(ge=1, description="Rows present in both versions.")
    retained_rmse_current: float = Field(
        description="In-sample residual RMSE of the current model on the retained rows."
    )
    retained_rmse_candidate: float = Field(
        description="The same for the candidate refitted with the new observations. A "
                    "large increase means the new observations conflict with the old data."
    )
    verdict: UpdateVerdict
    message: str


class ModelUpdate(Entity):
    """A proposed change of the data a dataset's model is fitted to. It has no effect
    until a human approves it; an approved update can be rolled back."""

    project_id: str
    dataset_id: str
    status: ModelUpdateStatus = ModelUpdateStatus.CANDIDATE
    base_version: int = Field(ge=1, description="Active data version when it was proposed.")
    base_training_sha256: str
    result_ids: list[str] = Field(description="Observations in the candidate's data, in order.")
    new_result_ids: list[str] = Field(min_length=1)
    excluded_result_ids: list[str] = Field(default_factory=list)
    n_rows_before: int = Field(ge=1)
    n_rows_after: int = Field(ge=1)
    training_sha256: str
    comparison: UpdateComparison
    random_seed: int
    proposed_by: str
    model_version: int | None = Field(default=None, description="Assigned on approval.")
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None

    @model_validator(mode="after")
    def _decision_consistent(self) -> "ModelUpdate":
        decided = self.status is not ModelUpdateStatus.CANDIDATE
        if decided != (self.decided_by is not None and self.decided_at is not None
                       and bool(self.decision_reason)):
            raise ValueError("a decided update needs who, when and why; a candidate has none")
        if (self.status is ModelUpdateStatus.APPROVED) != (self.model_version is not None):
            raise ValueError("only an approved update has a model version")
        return self


class ActivationKind(StrEnum):
    APPROVAL = "approval"
    ROLLBACK = "rollback"


class ModelActivation(Entity):
    """One entry of a dataset's version history. The latest entry is the active version;
    version 1 is the dataset alone (``update_id`` None)."""

    project_id: str
    dataset_id: str
    model_version: int = Field(ge=1)
    update_id: str | None = None
    kind: ActivationKind
    activated_by: str
    reason: str = Field(min_length=1)


class CalibrationKind(StrEnum):
    APPLY = "apply"
    WITHDRAW = "withdraw"


class IntervalCalibration(Entity):
    """One entry of the append-only history of interval factors of a dataset. The
    latest entry for the active data version decides the factor applied to the
    intervals of new predictions; a withdrawal has factor 1."""

    project_id: str
    dataset_id: str
    model_version: int = Field(ge=1, description="Data version it was estimated for.")
    kind: CalibrationKind
    factor: float = Field(gt=0, allow_inf_nan=False)
    interval_level: float | None = None
    n_observations: int = Field(ge=0)
    decided_by: str
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def _withdrawal_is_neutral(self) -> "IntervalCalibration":
        if self.kind is CalibrationKind.WITHDRAW and self.factor != 1.0:
            raise ValueError("a withdrawal restores the factor 1")
        return self


class SimulationRequest(Entity):
    project_id: str
    backend: str
    model_name: str
    parameters: dict[str, Quantity] = Field(default_factory=dict)
    initial_conditions: dict[str, Any] = Field(default_factory=dict)
    boundary_conditions: dict[str, Any] = Field(default_factory=dict)
    random_seed: int | None = None
    max_seconds: float = Field(default=60.0, gt=0)


class ConservationCheck(SISModel):
    quantity: str
    relative_error: float
    tolerance: float
    passed: bool


class SimulationResult(Entity):
    request_id: str
    status: TaskStatus
    outputs: dict[str, Any] = Field(default_factory=dict)
    software_versions: dict[str, str] = Field(default_factory=dict)
    simplifications: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    conservation_checks: list[ConservationCheck] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING
    physically_validated: bool = Field(
        default=False, description="A visualisation is not a physically validated simulation."
    )


class ValidationCheck(SISModel):
    name: str
    passed: bool
    detail: str = ""


class ValidationReport(Entity):
    target_type: str
    target_id: str
    kind: ValidationKind
    status: ValidationStatus
    checks: list[ValidationCheck] = Field(default_factory=list)
