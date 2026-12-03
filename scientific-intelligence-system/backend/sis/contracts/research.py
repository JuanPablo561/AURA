"""Projects, questions, tasks, documents, evidence, claims, arguments, hypotheses."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field, model_validator

from sis.contracts.base import (
    Budget,
    Entity,
    EpistemicClass,
    SISModel,
    TaskStatus,
    ValidationStatus,
    utcnow,
)


class ResearchProject(Entity):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    owner_id: str
    member_ids: list[str] = Field(default_factory=list)
    domain_tags: list[str] = Field(default_factory=list)
    archived: bool = False
    budget: Budget = Field(default_factory=Budget)

    def can_access(self, user_id: str) -> bool:
        return user_id == self.owner_id or user_id in self.member_ids


class ScientificQuestion(Entity):
    project_id: str
    text: str = Field(min_length=1)
    detected_domains: list[str] = Field(default_factory=list)


class ResearchTask(Entity):
    project_id: str
    question_id: str | None = None
    kind: str
    status: TaskStatus = TaskStatus.QUEUED
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    assigned_agent_id: str | None = None
    budget: Budget = Field(default_factory=Budget)
    idempotency_key: str | None = None
    error: str | None = None


class PublicationType(StrEnum):
    PEER_REVIEWED = "peer_reviewed"
    PREPRINT = "preprint"
    RETRACTED = "retracted"
    UNKNOWN = "unknown"


class ScientificDocument(Entity):
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=1600, le=2200)
    journal: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    source_connector: str
    publication_type: PublicationType = PublicationType.UNKNOWN
    abstract: str | None = None
    license: str | None = None

    @model_validator(mode="after")
    def _needs_identifier(self) -> "ScientificDocument":
        if not (self.doi or self.pmid or self.pmcid):
            raise ValueError("a document needs a DOI, PMID or PMCID so it can be verified")
        return self


class ProjectLibraryEntry(SISModel):
    """A document saved into one project's library, with who added it and when."""

    project_id: str
    document: ScientificDocument
    added_by: str
    added_at: datetime = Field(default_factory=utcnow)


class ScientificEvidence(Entity):
    """A retrieved fragment. It always keeps its source, identifier, location and date."""

    document_id: str
    identifier: str = Field(description="DOI or equivalent identifier of the source.")
    excerpt: str = Field(min_length=1)
    location: str = Field(description="Section/page/paragraph inside the document.")
    retrieved_at: datetime = Field(default_factory=utcnow)
    relevance_score: float | None = None
    quality_notes: list[str] = Field(default_factory=list)


class ScientificClaim(Entity):
    text: str = Field(min_length=1)
    epistemic_class: EpistemicClass
    evidence_ids: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING

    @model_validator(mode="after")
    def _facts_need_evidence(self) -> "ScientificClaim":
        if self.epistemic_class is EpistemicClass.EVIDENCE_BACKED_FACT and not self.evidence_ids:
            raise ValueError("an evidence-backed fact must reference at least one evidence item")
        return self


class ReasoningMode(StrEnum):
    DEDUCTIVE = "deductive"
    INDUCTIVE = "inductive"
    ABDUCTIVE = "abductive"
    CAUSAL = "causal"
    COUNTERFACTUAL = "counterfactual"
    PROBABILISTIC = "probabilistic"
    ANALOGICAL = "analogical"


class VariableRelation(SISModel):
    cause: str
    effect: str
    relation: str = Field(description="e.g. 'increases', 'decreases', 'correlates_with'.")
    is_causal_claim: bool = False


class ScientificArgument(Entity):
    reasoning_mode: ReasoningMode
    premises: list[str] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    variable_relations: list[VariableRelation] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    conclusion: str
    limitations: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)


class HypothesisRevision(SISModel):
    version: int
    changed_at: datetime = Field(default_factory=utcnow)
    changed_by: str
    summary: str


class Hypothesis(Entity):
    project_id: str
    statement: str = Field(min_length=1)
    mechanism: str | None = None
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    confounders: list[str] = Field(default_factory=list)
    falsifiability_conditions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING
    history: list[HypothesisRevision] = Field(default_factory=list)
