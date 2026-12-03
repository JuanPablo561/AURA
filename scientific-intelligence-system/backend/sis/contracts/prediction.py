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


class ExperimentalDataset(Entity):
    project_id: str
    name: str
    variables: list[VariableSpec] = Field(min_length=1)
    n_rows: int = Field(ge=0)
    is_synthetic: bool = Field(description="Mandatory: synthetic data must be labelled as such.")
    content_sha256: str
    license: str | None = None

    @model_validator(mode="after")
    def _synthetic_flag_consistent(self) -> "ExperimentalDataset":
        if self.is_synthetic != self.provenance.is_synthetic:
            raise ValueError("is_synthetic must match provenance.is_synthetic")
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
