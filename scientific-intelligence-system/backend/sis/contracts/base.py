"""Shared building blocks for all SIS contracts (schema version 1.0)."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"


def new_id() -> str:
    return uuid4().hex


def utcnow() -> datetime:
    return datetime.now(UTC)


class SISModel(BaseModel):
    """Base for every contract: unknown fields are rejected, not silently dropped."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class ValidationStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    UNVERIFIED = "unverified"
    CONTRADICTED = "contradicted"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    FAILED = "failed"


class ValidationKind(StrEnum):
    """Computational validation is never a substitute for experimental validation."""

    COMPUTATIONAL = "computational"
    EXPERIMENTAL = "experimental"


class EpistemicClass(StrEnum):
    EVIDENCE_BACKED_FACT = "evidence_backed_fact"
    EXPERIMENTAL_OBSERVATION = "experimental_observation"
    MATHEMATICAL_RESULT = "mathematical_result"
    LOGICAL_INFERENCE = "logical_inference"
    STATISTICAL_INFERENCE = "statistical_inference"
    PREDICTION = "prediction"
    HYPOTHESIS = "hypothesis"
    SPECULATION = "speculation"
    UNKNOWN = "unknown"


class UncertaintyKind(StrEnum):
    ALEATORIC = "aleatoric"
    MODEL = "model"
    EPISTEMIC = "epistemic"  # caused by lack of knowledge


class RiskLevel(StrEnum):
    NONE = "none"
    LOW = "low"
    ELEVATED = "elevated"
    HIGH = "high"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class ImplementationStatus(StrEnum):
    """Honest status of a component. Never report PLANNED work as IMPLEMENTED."""

    IMPLEMENTED = "implemented"
    PARTIAL = "partial"
    INTERFACE_ONLY = "interface_only"
    PLANNED = "planned"


class Provenance(SISModel):
    source: str = Field(description="Where this item came from (connector, user upload, engine).")
    created_by: str = Field(description="User id or component id that produced it.")
    method: str | None = None
    is_synthetic: bool = Field(
        default=False, description="True for synthetic data. Must never be shown as real results."
    )
    retrieved_at: datetime | None = None


class Entity(SISModel):
    id: str = Field(default_factory=new_id)
    schema_version: Literal["1.0"] = "1.0"
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    provenance: Provenance


class Quantity(SISModel):
    """A number with an explicit unit. Bare numbers are not accepted for physical values."""

    value: float
    unit: str


class Budget(SISModel):
    max_llm_calls: int = Field(default=0, ge=0)
    max_iterations: int = Field(default=1, ge=1)
    max_seconds: float = Field(default=60.0, gt=0)
    max_cost_usd: float = Field(default=0.0, ge=0)
