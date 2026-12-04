"""FastAPI entry point (REST API v1).

Run:  uvicorn sis.api.app:create_app --factory --app-dir backend
"""

import math
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Engine

from sis import __version__
from sis.agents.registry import AgentRegistry, default_registry
from sis.connectors.crossref import CrossrefConnector, user_agent
from sis.connectors.datacite import DataCiteConnector
from sis.connectors.europepmc import EuropePmcConnector
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import InvalidIdentifierError
from sis.connectors.pubmed import PubMedConnector
from sis.contracts import (
    ActivationKind,
    AgentSpec,
    AuditEvent,
    CalibrationKind,
    ExperimentalDataset,
    ExperimentalResult,
    IntervalCalibration,
    ModelActivation,
    ModelEvaluation,
    ModelUpdate,
    ModelUpdateStatus,
    Prediction,
    ProjectLibraryEntry,
    Provenance,
    Quantity,
    ResearchProject,
    SafetyAssessment,
    SafetyDecision,
    SafetyStage,
    ScientificDocument,
    ScientificEvidence,
    SISModel,
)
from sis.contracts.base import TaskStatus
from sis.core.config import Settings, get_settings
from sis.engines.biofabrication import pipe_flow, rheology
from sis.engines.capabilities import CAPABILITIES, Capability
from sis.engines.mathematical.units import UnitError, is_known_unit, scalar_to_si, to_si
from sis.engines.predictive import engine as predictive
from sis.engines.predictive.models import MODEL_DESCRIPTIONS, MODEL_NAMES
from sis.engines.simulation import heat_diffusion
from sis.governance.audit import AuditLog
from sis.interfaces import (
    CandidateExistsError,
    DatasetInUseError,
    ExperimentRepository,
    MemoryRepository,
    RetrievalEngine,
    SafetyPolicy,
    ScientificDataConnector,
)
from sis.orchestration.router import IntentClassification, classify
from sis.repositories.database import make_engine, require_current_schema
from sis.repositories.experiments import InMemoryExperimentStore, SqlExperimentStore
from sis.repositories.flow_tasks import SqlFlowTaskStore
from sis.repositories.memory import InMemoryRepository
from sis.repositories.sql import SqlRepository
from sis.security.auth import ApiKeyAuthenticator, AuthNotConfiguredError, Principal
from sis.security.policies import RuleBasedSafetyPolicy
from sis.services import experiments, model_updates, monitoring
from sis.services.ingestion import (
    IngestionFailedError,
    IngestionRefusedError,
    IngestionReport,
    ingest_open_access,
)
from sis.services.literature_flow import (
    AllSourcesUnavailableError,
    CandidateList,
    LiteratureFlowReport,
    Progress,
    find_candidates,
    run_literature_flow,
)
from sis.services.references import (
    PubMedReferenceCheck,
    PubMedReferenceInput,
    ReferenceCheck,
    ReferenceInput,
    verify_reference,
)
from sis.services.retrieval import RETRIEVER_ID, LibrarySparseRetrieval
from sis.services.tasks import FlowProjectGoneError, FlowTask, FlowTaskRunner


class Services:
    """Explicit dependency container; swap implementations here, not in the routes."""

    def __init__(
        self, settings: Settings, http_transport: httpx.BaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.crossref_http = HttpClient(
            settings.crossref_base_url,
            user_agent=user_agent(settings.connector_contact_email),
            timeout_seconds=settings.connector_timeout_seconds,
            min_interval_seconds=settings.connector_min_interval_seconds,
            transport=http_transport,
        )
        self.crossref = CrossrefConnector(self.crossref_http)
        self.datacite_http = HttpClient(
            settings.datacite_base_url,
            user_agent=user_agent(),
            timeout_seconds=settings.connector_timeout_seconds,
            min_interval_seconds=settings.connector_min_interval_seconds,
            transport=http_transport,
        )
        self.datacite = DataCiteConnector(self.datacite_http)
        self.europepmc_http = HttpClient(
            settings.europepmc_base_url,
            user_agent=user_agent(settings.connector_contact_email),
            timeout_seconds=settings.connector_timeout_seconds,
            min_interval_seconds=settings.connector_min_interval_seconds,
            transport=http_transport,
        )
        self.europepmc = EuropePmcConnector(self.europepmc_http)
        self.pubmed_http = HttpClient(
            settings.pubmed_base_url,
            user_agent=user_agent(settings.connector_contact_email),
            timeout_seconds=settings.connector_timeout_seconds,
            min_interval_seconds=max(
                settings.connector_min_interval_seconds, settings.ncbi_min_interval_seconds
            ),
            transport=http_transport,
        )
        self.pubmed = PubMedConnector(self.pubmed_http, settings.connector_contact_email)
        # Path segment under /literature -> connector. Adding a source means adding it here.
        self.literature: dict[str, ScientificDataConnector] = {
            "crossref": self.crossref, "europepmc": self.europepmc, "pubmed": self.pubmed,
        }
        self.auth = ApiKeyAuthenticator(settings.api_keys)
        self.audit = AuditLog(settings.audit_log_path)
        self.safety: SafetyPolicy = RuleBasedSafetyPolicy()
        self.agents: AgentRegistry = default_registry()
        self.engine: Engine | None = None
        self.repository: MemoryRepository
        self.experiments: ExperimentRepository
        if settings.database_url:
            self.engine = make_engine(settings.database_url)
            try:
                require_current_schema(self.engine)  # fail fast; never auto-migrate
            except Exception:
                self.engine.dispose()
                raise
            self.repository = SqlRepository(self.engine)
            self.experiments = SqlExperimentStore(self.engine)
            self.storage = "postgresql"
        else:
            self.repository = InMemoryRepository()
            self.experiments = InMemoryExperimentStore()
            self.storage = "memory"
        self.retrieval: RetrievalEngine = LibrarySparseRetrieval(self.repository)
        self.flow_tasks = FlowTaskRunner(
            store=SqlFlowTaskStore(self.engine) if self.engine is not None else None
        )

    def close(self) -> None:
        self.flow_tasks.close()
        for http in (self.crossref_http, self.datacite_http, self.europepmc_http, self.pubmed_http):
            http.close()
        if self.engine is not None:
            self.engine.dispose()


# ---- request / response schemas -------------------------------------------------------


class ProjectCreate(SISModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    domain_tags: list[str] = Field(default_factory=list, max_length=20)


class ProjectRename(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")


class TextIn(SISModel):
    text: str = Field(min_length=1)
    stage: SafetyStage = SafetyStage.USER_INPUT


class RheologyFitRequest(SISModel):
    shear_rate: list[float] = Field(min_length=4)
    shear_rate_unit: str = "1/s"
    viscosity: list[float] | None = None
    viscosity_unit: str = "Pa*s"
    shear_stress: list[float] | None = None
    shear_stress_unit: str = "Pa"
    models: list[str] | None = None
    is_synthetic: bool = Field(description="Declare whether the data are synthetic.")
    notes: str = Field(
        default="", max_length=1000, description="Provenance of the data; echoed back and audited."
    )


class RheologyFitResponse(SISModel):
    data_is_synthetic: bool
    notes: str = ""
    result: rheology.RheologyComparison


class PipeFlowRequest(SISModel):
    flow_rate: Quantity
    radius: Quantity
    length: Quantity
    consistency_k_si: float = Field(gt=0, description="K in Pa*s^n (SI).")
    flow_index_n: float = Field(gt=0, le=3)
    density: Quantity | None = None


class PredictiveVariable(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$")
    unit: str = Field(
        min_length=1, max_length=40,
        description="Unit of the values; use 'dimensionless' when there is none.",
    )
    values: list[float] = Field(min_length=1)


GroupLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60,
                           pattern=r"^[^\x00-\x1f]+$"),
]


class RegressionRequest(SISModel):
    inputs: list[PredictiveVariable] = Field(min_length=1, max_length=8)
    output: PredictiveVariable
    query_points: list[dict[str, float]] = Field(
        default_factory=list, max_length=200,
        description="Points to predict: one value per input name, in that input's unit.",
    )
    models: list[str] | None = None
    test_fraction: float = Field(default=0.25, ge=0.1, le=0.5)
    interval_level: float = Field(default=0.95, ge=0.5, lt=1.0)
    seed: int = Field(default=20261203, ge=0, le=2**32 - 1)
    groups: list[GroupLabel] | None = Field(
        default=None,
        description="One label per row (sample, batch, donor, run). Whole groups are "
                    "held out for testing. Not used as a model input.",
    )
    order: list[float] | None = Field(
        default=None,
        description="One time value per row, in any unit. The latest rows are held out. "
                    "Not used as a model input. Cannot be combined with groups.",
    )
    is_synthetic: bool = Field(description="Declare whether the data are synthetic.")
    notes: str = Field(
        default="", max_length=1000, description="Provenance of the data; echoed back and audited."
    )


class DatasetCreate(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f]+$")
    inputs: list[PredictiveVariable] = Field(min_length=1, max_length=8)
    output: PredictiveVariable
    groups: list[GroupLabel] | None = Field(
        default=None, description="One label per row (sample, batch, donor, run): models "
                                  "fitted to this table are tested on whole groups.",
    )
    order: list[float] | None = Field(
        default=None, description="One time value per row: models fitted to this table "
                                  "are tested on its latest rows. Not with groups.",
    )
    is_synthetic: bool = Field(description="Declare whether the data are synthetic.")
    license: str | None = Field(default=None, max_length=200)
    notes: str = Field(default="", max_length=1000, description="Provenance of the data.")


class DatasetDetail(SISModel):
    dataset: ExperimentalDataset
    columns: dict[str, list[float]]


PageLimit = Annotated[int | None, Query(ge=1, le=200)]
PageOffset = Annotated[int, Query(ge=0, le=2**63 - 1)]


class StoredPredictionRequest(SISModel):
    query_points: list[dict[str, float]] = Field(min_length=1, max_length=200)
    models: list[str] | None = None
    test_fraction: float = Field(default=0.25, ge=0.1, le=0.5)
    interval_level: float = Field(default=0.95, ge=0.5, lt=1.0)
    seed: int = Field(default=20261203, ge=0, le=2**32 - 1)
    question: str = Field(default="", max_length=500)


class ObservationCreate(SISModel):
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=40)
    observed_at: datetime | None = Field(
        default=None, description="When the value was measured; now if omitted."
    )


class ObservationView(SISModel):
    result: ExperimentalResult
    comparison: experiments.Comparison


class PredictionDetail(SISModel):
    prediction: Prediction
    evaluation: ModelEvaluation
    intact: bool = Field(description="Stored content still matches its frozen hash.")
    n_observations: int = Field(description="All observations, not only this page.")
    observations: list[ObservationView]


class ModelUpdateProposal(SISModel):
    exclude_result_ids: list[str] = Field(
        default_factory=list, max_length=500,
        description="Observations to leave out of the candidate (e.g. a faulty run).",
    )
    seed: int = Field(default=20261203, ge=0, le=2**32 - 1)


class ModelUpdateDecision(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    approve: bool
    reason: str = Field(min_length=10, max_length=1000, pattern=r"^[^\x00]+$")


class ModelRollback(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    to_version: int = Field(ge=1)
    reason: str = Field(min_length=10, max_length=1000, pattern=r"^[^\x00]+$")


class ModelState(SISModel):
    scope: str = (
        "A data version is the stored dataset plus the observations approved into it; "
        "the model is refitted from that data on every prediction. Version 1 is the "
        "dataset alone."
    )
    active_version: int
    active_update_id: str | None
    n_training_rows: int
    n_new_observations: int = Field(
        description="Usable observations not in the active version."
    )
    min_new_observations: int
    is_owner: bool = Field(description="Whether the caller owns the project.")
    next_version: int = Field(description="Version number assigned on the next approval.")
    pending_update: ModelUpdate | None = Field(
        description="Undecided candidate, regardless of the page of updates."
    )
    updates: list[ModelUpdate]
    history: list[ModelActivation]


class MonitoringReport(SISModel):
    scope: str = (
        "Observations recorded after predictions of the active data version were "
        "frozen, judged against the model's own intervals. Reading this report "
        "changes nothing."
    )
    data_version: int
    drift: monitoring.DriftReport
    calibration: monitoring.CalibrationReport
    applied_factor: float = Field(
        description="Factor applied to the intervals of new predictions (1: none)."
    )
    applied_calibration_id: str | None
    calibration_history: list[IntervalCalibration]


class CalibrationApply(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    expected_factor: float = Field(gt=0, allow_inf_nan=False)
    reason: str = Field(min_length=10, max_length=1000, pattern=r"^[^\x00]+$")


class CalibrationWithdraw(SISModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=10, max_length=1000, pattern=r"^[^\x00]+$")


class RegressionResponse(SISModel):
    data_is_synthetic: bool
    notes: str = ""
    result: predictive.PredictionReport


class LibraryAdd(SISModel):
    """Exactly one identifier. It decides the source: DOI -> Crossref, PMID -> PubMed,
    PMCID -> Europe PMC."""

    doi: str | None = Field(default=None, min_length=1, max_length=400)
    pmid: str | None = Field(default=None, min_length=1, max_length=40)
    pmcid: str | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode="after")
    def _exactly_one(self) -> "LibraryAdd":
        if sum(value is not None for value in (self.doi, self.pmid, self.pmcid)) != 1:
            raise ValueError("provide exactly one of doi, pmid or pmcid")
        return self


class FragmentPage(SISModel):
    note: str = (
        "Retrieved full text of an open-access article: untrusted content and not verified "
        "facts. Each fragment carries its location, identifier, licence and retrieval date."
    )
    document_id: str
    total: int
    offset: int
    fragments: list[ScientificEvidence]


class SearchHit(SISModel):
    rank: int
    score: float = Field(description="Lexical rank in [0, 1). Not a probability.")
    fragment: ScientificEvidence
    document: ScientificDocument


class SearchResponse(SISModel):
    query: str
    retriever: str = RETRIEVER_ID
    scope: str = (
        "Lexical search over the ingested open-access full text of this project's library "
        "only. Synonyms and paraphrases are missed. Results are retrieved text, not "
        "verified facts; scores order one query's results and mean nothing else."
    )
    documents_in_library: int
    documents_with_full_text: int
    fragments_searched: int
    evidence_found: bool
    message: str
    results: list[SearchHit]


class LiteratureFlowRequest(SISModel):
    question: str = Field(min_length=3, max_length=300)
    per_source_limit: int = Field(default=3, ge=1, le=5)
    max_documents: int = Field(default=5, ge=1, le=10)
    max_fragments: int = Field(default=20, ge=1, le=50)
    ingest_full_text: bool = True
    selected_keys: list[Annotated[str, Field(min_length=5, max_length=420)]] | None = Field(
        default=None, min_length=1, max_length=10,
        description="Keys from /literature-flow/candidates. When given, exactly these "
                    "works are saved and max_documents is ignored.",
    )


class CandidatesRequest(SISModel):
    question: str = Field(min_length=3, max_length=300)
    per_source_limit: int = Field(default=3, ge=1, le=5)


class ReferenceVerifyRequest(SISModel):
    references: list[ReferenceInput | PubMedReferenceInput] = Field(
        min_length=1, max_length=25, description="Each citation needs one DOI or PMID."
    )


class ReferenceVerifyResponse(SISModel):
    scope: str = (
        "Checks DOI records in Crossref and DataCite and PMID records in PubMed, "
        "with optional title matching. "
        "Does not verify that a claim is supported by the cited work."
    )
    summary: dict[str, int]
    results: list[ReferenceCheck | PubMedReferenceCheck]


class AuditVerification(SISModel):
    intact: bool
    events_checked: int
    first_broken_index: int | None


# ---- application factory ---------------------------------------------------------------


def create_app(
    settings: Settings | None = None, http_transport: httpx.BaseTransport | None = None
) -> FastAPI:
    """Build the app. ``http_transport`` replaces the network layer of external
    connectors (used by tests to replay recorded responses)."""
    services = Services(settings or get_settings(), http_transport)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            services.close()

    app = FastAPI(
        title="Scientific Intelligence System API",
        version=__version__,
        description="See /api/v1/system/capabilities for the real status of each component.",
        lifespan=lifespan,
    )
    app.state.services = services

    def get_services(request: Request) -> Services:
        return request.app.state.services  # type: ignore[no-any-return]

    Svc = Annotated[Services, Depends(get_services)]

    def audit(
        svc: Services, actor: str, action: str, resource_type: str, outcome: str,
        resource_id: str | None = None, project_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        svc.audit.record(
            AuditEvent(
                actor_id=actor, action=action, resource_type=resource_type,
                resource_id=resource_id, project_id=project_id, outcome=outcome,
                details=details or {},
            )
        )

    def current_principal(
        svc: Svc, x_api_key: Annotated[str | None, Header()] = None
    ) -> Principal:
        try:
            principal = svc.auth.authenticate(x_api_key)
        except AuthNotConfiguredError:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Authentication is not configured (set SIS_API_KEYS). Refusing all requests.",
            ) from None
        if principal is None:
            audit(svc, "anonymous", "authenticate", "api", "denied")
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key.")
        return principal

    User = Annotated[Principal, Depends(current_principal)]

    def screen(svc: Services, user: Principal, text: str, action: str) -> SafetyAssessment:
        """Mandatory safety screening. Raises 403 on BLOCK and on REVIEW (no approval flow yet)."""
        if len(text) > svc.settings.max_text_chars:
            raise HTTPException(413, "Text too long.")
        assessment = svc.safety.assess(text, SafetyStage.USER_INPUT)
        if assessment.decision is not SafetyDecision.ALLOW:
            audit(svc, user.user_id, action, "safety", "blocked",
                  details={"assessment": assessment.model_dump(mode="json")})
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                {
                    "message": "Request stopped by the safety policy."
                    if assessment.decision is SafetyDecision.BLOCK
                    else "Request needs human biosafety review, which is not available yet.",
                    "assessment": assessment.model_dump(mode="json"),
                },
            )
        return assessment

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "storage": services.storage}

    v1 = APIRouter(prefix="/api/v1")

    @v1.get("/system/capabilities", tags=["system"])
    def capabilities(user: User) -> list[Capability]:
        return list(CAPABILITIES)

    @v1.post("/projects", status_code=status.HTTP_201_CREATED, tags=["projects"])
    def create_project(body: ProjectCreate, svc: Svc, user: User) -> ResearchProject:
        screen(svc, user, f"{body.name}\n{body.description}", "project.create")
        project = svc.repository.add_project(
            ResearchProject(
                name=body.name, description=body.description, domain_tags=body.domain_tags,
                owner_id=user.user_id,
                provenance=Provenance(source="api", created_by=user.user_id),
            )
        )
        audit(svc, user.user_id, "project.create", "project", "success",
              resource_id=project.id, project_id=project.id)
        return project

    @v1.get("/projects", tags=["projects"])
    def list_projects(svc: Svc, user: User) -> list[ResearchProject]:
        return svc.repository.list_projects_for(user.user_id)

    @v1.get("/projects/{project_id}", tags=["projects"])
    def get_project(project_id: str, svc: Svc, user: User) -> ResearchProject:
        project = svc.repository.get_project(project_id)
        # Same answer for "missing" and "not yours" so project ids cannot be probed.
        if project is None or not project.can_access(user.user_id):
            audit(svc, user.user_id, "project.read", "project", "denied", resource_id=project_id)
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
        return project

    @v1.patch("/projects/{project_id}", tags=["projects"])
    def rename_project(
        project_id: str, body: ProjectRename, svc: Svc, user: User
    ) -> ResearchProject:
        """Change the project name. Only the owner can rename it."""
        project = accessible_project(svc, user, project_id)
        if project.owner_id != user.user_id:
            audit(svc, user.user_id, "project.rename", "project", "denied",
                  resource_id=project_id, project_id=project_id)
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can rename it.")
        screen(svc, user, body.name, "project.rename")
        renamed = svc.repository.rename_project(project_id, user.user_id, body.name)
        if renamed is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
        audit(svc, user.user_id, "project.rename", "project", "success",
              resource_id=project_id, project_id=project_id)
        return renamed

    @v1.delete("/projects/{project_id}", status_code=204, tags=["projects"])
    def delete_project(project_id: str, svc: Svc, user: User) -> None:
        """Delete a project with its library entries. Only the owner may do it. The works
        themselves and their ingested text are shared between projects and are kept.
        Irreversible."""
        project = accessible_project(svc, user, project_id)
        if project.owner_id != user.user_id:
            audit(svc, user.user_id, "project.delete", "project", "denied",
                  resource_id=project_id, project_id=project_id)
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can delete it.")
        svc.repository.delete_project(project_id)
        svc.experiments.forget_project(project_id)
        audit(svc, user.user_id, "project.delete", "project", "success",
              resource_id=project_id, project_id=project_id,
              details={"name": project.name})

    def accessible_project(svc: Services, user: Principal, project_id: str) -> ResearchProject:
        project = svc.repository.get_project(project_id)
        if project is None or not project.can_access(user.user_id):
            audit(svc, user.user_id, "project.read", "project", "denied", resource_id=project_id)
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
        return project

    @v1.post("/projects/{project_id}/documents", tags=["library"])
    def library_add(
        project_id: str, body: LibraryAdd, response: Response, svc: Svc, user: User
    ) -> ProjectLibraryEntry:
        """Save a work into the project library. The metadata always comes from the source
        at save time (DOI -> Crossref, PMID -> PubMed, PMCID -> Europe PMC): clients cannot
        submit their own bibliographic record. A work already stored under another of its
        identifiers is recognised and not duplicated."""
        accessible_project(svc, user, project_id)
        connector: ScientificDataConnector
        if body.doi is not None:
            connector, identifier = svc.crossref, body.doi
        elif body.pmid is not None:
            connector, identifier = svc.pubmed, body.pmid
        else:
            connector, identifier = svc.europepmc, body.pmcid or ""
        source = connector.source_name
        try:
            document = connector.fetch(identifier)
        except InvalidIdentifierError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ConnectorUnavailableError as exc:
            raise HTTPException(503, f"{source} could not be consulted: {exc}") from exc
        if document is None:
            audit(svc, user.user_id, "library.add", "document", "not_found",
                  project_id=project_id,
                  details={"identifier": identifier[:300], "source": source})
            raise HTTPException(404, f"No such record in {source}; nothing was saved.")
        entry, created = svc.repository.save_document(project_id, document, user.user_id)
        audit(svc, user.user_id, "library.add", "document", "success",
              resource_id=entry.document.id, project_id=project_id,
              details={"identifier": identifier[:300], "source": source,
                       "newly_added": created})
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return entry

    @v1.get("/projects/{project_id}/documents", tags=["library"])
    def library_list(project_id: str, svc: Svc, user: User) -> list[ProjectLibraryEntry]:
        accessible_project(svc, user, project_id)
        return svc.repository.list_documents(project_id)

    @v1.delete(
        "/projects/{project_id}/documents/{document_id}", status_code=204, tags=["library"]
    )
    def library_remove(project_id: str, document_id: str, svc: Svc, user: User) -> None:
        """Remove a work from this project's library. Other projects are unaffected."""
        accessible_project(svc, user, project_id)
        if not svc.repository.remove_document(project_id, document_id):
            raise HTTPException(404, "Document is not in this project's library.")
        audit(svc, user.user_id, "library.remove", "document", "success",
              resource_id=document_id, project_id=project_id)

    def library_entry(
        svc: Services, user: Principal, project_id: str, document_id: str
    ) -> ProjectLibraryEntry:
        accessible_project(svc, user, project_id)
        entry = svc.repository.get_library_entry(project_id, document_id)
        if entry is None:
            raise HTTPException(404, "Document is not in this project's library.")
        return entry

    @v1.post("/projects/{project_id}/documents/{document_id}/fulltext", tags=["library"])
    def library_ingest(
        project_id: str, document_id: str, svc: Svc, user: User
    ) -> IngestionReport:
        """Ingest the open-access full text of a library document from Europe PMC and
        split it into located fragments. Refused (409) unless Europe PMC reports the
        article as open access with a Creative Commons licence. Re-running replaces the
        fragments."""
        entry = library_entry(svc, user, project_id, document_id)

        def record(outcome: str, **details: Any) -> None:
            audit(svc, user.user_id, "library.ingest", "document", outcome,
                  resource_id=document_id, project_id=project_id, details=details)

        try:
            report = ingest_open_access(
                entry.document, project_id=project_id, user_id=user.user_id,
                connector=svc.europepmc, repository=svc.repository, safety=svc.safety,
            )
        except IngestionRefusedError as exc:
            record("refused", reason=exc.reason)
            raise HTTPException(409, {"reason": exc.reason, "message": str(exc)}) from exc
        except IngestionFailedError as exc:
            record("error", message=str(exc))
            raise HTTPException(502, f"Europe PMC full text could not be used: {exc}") from exc
        except ConnectorUnavailableError as exc:
            record("error", message="source unavailable")
            raise HTTPException(
                503, f"Europe PMC could not be consulted: {exc}. Nothing was changed."
            ) from exc
        record("success", pmcid=report.pmcid, licence=report.licence,
               fragments=report.fragments, flagged=report.flagged_fragments)
        return report

    @v1.get("/projects/{project_id}/documents/{document_id}/fragments", tags=["library"])
    def library_fragments(
        project_id: str, document_id: str, svc: Svc, user: User,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> FragmentPage:
        library_entry(svc, user, project_id, document_id)
        return FragmentPage(
            document_id=document_id, total=svc.repository.count_fragments(document_id),
            offset=offset,
            fragments=svc.repository.list_fragments(document_id, limit=limit, offset=offset),
        )

    @v1.get("/projects/{project_id}/search", tags=["library"])
    def library_search(
        project_id: str, svc: Svc, user: User,
        q: Annotated[str, Query(min_length=3, max_length=300)],
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
    ) -> SearchResponse:
        """Search the ingested full text of this project's library. An empty result is
        reported as such and never padded with weaker material."""
        accessible_project(svc, user, project_id)
        screen(svc, user, q, "library.search")
        library = {e.document.id: e.document for e in svc.repository.list_documents(project_id)}
        counts = {i: svc.repository.count_fragments(i) for i in library}
        fragments = svc.retrieval.retrieve(project_id, q, k=limit)
        hits = [
            SearchHit(rank=rank, score=fragment.relevance_score or 0.0, fragment=fragment,
                      document=library[fragment.document_id])
            for rank, fragment in enumerate(fragments, start=1)
            if fragment.document_id in library  # defence in depth; the search is already scoped
        ]
        with_text = sum(1 for count in counts.values() if count)
        if hits:
            message = f"{len(hits)} fragment(s) share terms with the query."
            if any(h.document.publication_type == "retracted" for h in hits):
                message += " WARNING: at least one result comes from a retracted publication."
        else:
            message = (
                "No matching text was found. This is not evidence of absence: only "
                f"{with_text} of {len(library)} document(s) in this library have ingested "
                "full text, and the search is lexical."
            )
        audit(svc, user.user_id, "library.search", "project", "success", project_id=project_id,
              details={"results": len(hits), "fragments_searched": sum(counts.values())})
        return SearchResponse(
            query=q, documents_in_library=len(library), documents_with_full_text=with_text,
            fragments_searched=sum(counts.values()), evidence_found=bool(hits),
            message=message, results=hits,
        )

    @v1.post("/projects/{project_id}/literature-flow", tags=["library"])
    def literature_flow(
        project_id: str, body: LiteratureFlowRequest, svc: Svc, user: User
    ) -> LiteratureFlowReport:
        """Deterministic literature flow (no LLM): search every source with the question,
        save the top works into the library, ingest the open-access ones and return the
        fragments that share terms with the question, grouped by document. It collects
        and retrieves; it does not answer the question. Can take a minute or more."""
        accessible_project(svc, user, project_id)
        screen(svc, user, body.question, "literature.flow")
        try:
            report = flow_work(svc, user, project_id, body)(None)
        except AllSourcesUnavailableError as exc:
            audit(svc, user.user_id, "literature.flow", "project", "error",
                  project_id=project_id, details={"message": str(exc)})
            raise HTTPException(
                503, "No literature source could be consulted. Nothing was changed."
            ) from exc
        audit(svc, user.user_id, "literature.flow", "project", "success",
              project_id=project_id,
              details=flow_audit_details(report))
        return report

    def flow_work(
        svc: Services, user: Principal, project_id: str, body: LiteratureFlowRequest
    ) -> Callable[[Progress | None], LiteratureFlowReport]:
        return lambda progress: run_literature_flow(
            body.question, project_id=project_id, user_id=user.user_id,
            sources=list(svc.literature.values()), europepmc=svc.europepmc,
            repository=svc.repository, retrieval=svc.retrieval, safety=svc.safety,
            per_source_limit=body.per_source_limit, max_documents=body.max_documents,
            max_fragments=body.max_fragments, ingest_full_text=body.ingest_full_text,
            selected_keys=body.selected_keys, progress=progress,
        )

    def flow_audit_details(report: LiteratureFlowReport) -> dict[str, Any]:
        return {
            "pipeline": report.pipeline, "complete": report.complete,
            "sources": {s.source: s.status for s in report.sources},
            "documents": [
                {"id": d.document.id, "full_text": d.full_text, "hits": len(d.hits)}
                for d in report.documents
            ],
        }

    @v1.post("/projects/{project_id}/literature-flow/candidates", tags=["library"])
    def literature_candidates(
        project_id: str, body: CandidatesRequest, svc: Svc, user: User
    ) -> CandidateList:
        """Search every source with the question and list the candidates, merging a work
        found by several sources. Nothing is saved. Pass the chosen ``key`` values to the
        literature flow as ``selected_keys``."""
        accessible_project(svc, user, project_id)
        screen(svc, user, body.question, "literature.candidates")
        try:
            listing = find_candidates(
                body.question, project_id=project_id, sources=list(svc.literature.values()),
                repository=svc.repository, per_source_limit=body.per_source_limit,
            )
        except AllSourcesUnavailableError as exc:
            audit(svc, user.user_id, "literature.candidates", "project", "error",
                  project_id=project_id)
            raise HTTPException(503, "No literature source could be consulted.") from exc
        audit(svc, user.user_id, "literature.candidates", "project", "success",
              project_id=project_id,
              details={"candidates": len(listing.candidates), "complete": listing.complete})
        return listing

    @v1.post("/projects/{project_id}/literature-flow/tasks", status_code=202, tags=["library"])
    def literature_flow_start(
        project_id: str, body: LiteratureFlowRequest, svc: Svc, user: User
    ) -> FlowTask:
        """Start collection in the background. Poll for progress and results.
        PostgreSQL retains the status and reports. Interrupted tasks need a new submission."""
        accessible_project(svc, user, project_id)
        screen(svc, user, body.question, "literature.flow")

        def finished(task: FlowTask) -> None:
            if task.report is not None:
                audit(svc, user.user_id, "literature.flow", "project", "success",
                      resource_id=task.id, project_id=project_id,
                      details=flow_audit_details(task.report))
            elif task.status is TaskStatus.CANCELLED:
                audit(svc, user.user_id, "literature.flow", "project", "success",
                      resource_id=task.id, project_id=project_id,
                      details={"status": task.status})
            else:
                audit(svc, user.user_id, "literature.flow", "project", "error",
                      resource_id=task.id, project_id=project_id,
                      details={"message": (task.error or "")[:300]})

        try:
            task = svc.flow_tasks.submit(
                project_id, user.user_id, flow_work(svc, user, project_id, body), finished
            )
        except FlowProjectGoneError as exc:
            raise HTTPException(404, "Project not found.") from exc
        audit(svc, user.user_id, "literature.flow.start", "project", "success",
              resource_id=task.id, project_id=project_id)
        return task

    @v1.get("/projects/{project_id}/literature-flow/tasks/{task_id}", tags=["library"])
    def literature_flow_task(project_id: str, task_id: str, svc: Svc, user: User) -> FlowTask:
        accessible_project(svc, user, project_id)
        task = svc.flow_tasks.get(project_id, task_id)
        if task is None:
            raise HTTPException(404, "No such collection task.")
        return task

    @v1.post("/projects/{project_id}/literature-flow/tasks/{task_id}/cancel", tags=["library"])
    def cancel_literature_flow_task(
        project_id: str, task_id: str, svc: Svc, user: User
    ) -> FlowTask:
        """Cancel queued work or request a stop after the running task's current operation.
        The task creator or project owner may cancel. Existing library entries are retained."""
        project = accessible_project(svc, user, project_id)
        task = svc.flow_tasks.get(project_id, task_id)
        if task is None:
            raise HTTPException(404, "No such collection task.")
        if user.user_id not in (task.created_by, project.owner_id):
            audit(svc, user.user_id, "literature.flow.cancel", "project", "denied",
                  resource_id=task_id, project_id=project_id)
            raise HTTPException(403, "Only the task creator or the project owner can cancel it.")
        updated = svc.flow_tasks.cancel(project_id, task_id)
        if updated is None:
            raise HTTPException(404, "No such collection task.")
        audit(svc, user.user_id, "literature.flow.cancel", "project", "success",
              resource_id=task_id, project_id=project_id, details={"status": updated.status})
        return updated

    # ---- datasets, stored predictions, observations ----------------------------------

    @v1.post("/projects/{project_id}/datasets", tags=["experiments"])
    def dataset_add(
        project_id: str, body: DatasetCreate, response: Response, svc: Svc, user: User
    ) -> ExperimentalDataset:
        """Store a table of measurements in the project. The same table (names, units
        and values) is stored once: sending it again returns the existing record."""
        accessible_project(svc, user, project_id)
        variables = [*body.inputs, body.output]
        if len(body.output.values) * len(variables) > svc.settings.max_data_points:
            raise HTTPException(413, "Too many data points.")
        screen(svc, user, "\n".join([body.name, body.notes, *(v.name for v in variables),
                                     *sorted(set(body.groups or []))]),
               "dataset.add")
        try:
            dataset, columns = experiments.build_dataset(
                project_id=project_id, name=body.name,
                inputs=[(v.name, v.unit, v.values) for v in body.inputs],
                output=(body.output.name, body.output.unit, body.output.values),
                is_synthetic=body.is_synthetic, license=body.license,
                created_by=user.user_id, notes=body.notes, groups=body.groups,
                order=body.order,
            )
            stored, created = svc.experiments.add_dataset(dataset, columns)
        except experiments.DatasetInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:  # project deleted in between
            raise HTTPException(404, "Project not found.") from exc
        audit(svc, user.user_id, "dataset.add", "dataset", "success",
              resource_id=stored.id, project_id=project_id,
              details={"content_sha256": stored.content_sha256, "n_rows": stored.n_rows,
                       "row_relation": stored.row_relation,
                       "is_synthetic": stored.is_synthetic, "newly_added": created})
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return stored

    @v1.get("/projects/{project_id}/datasets", tags=["experiments"])
    def dataset_list(
        project_id: str, svc: Svc, user: User,
        limit: PageLimit = None, offset: PageOffset = 0, newest_first: bool = False,
    ) -> list[ExperimentalDataset]:
        """List dataset metadata, oldest first by default."""
        accessible_project(svc, user, project_id)
        return svc.experiments.list_datasets(
            project_id, limit=limit, offset=offset, newest_first=newest_first,
        )

    def stored_dataset(
        svc: Services, user: Principal, project_id: str, dataset_id: str
    ) -> tuple[ExperimentalDataset, dict[str, list[float]]]:
        accessible_project(svc, user, project_id)
        found = svc.experiments.get_dataset(project_id, dataset_id)
        if found is None:
            raise HTTPException(404, "Dataset not found in this project.")
        return found

    def dataset_metadata(
        svc: Services, project_id: str, dataset_id: str,
    ) -> ExperimentalDataset:
        """Look up metadata after checking access to the project."""
        dataset = svc.experiments.get_dataset_metadata(project_id, dataset_id)
        if dataset is None:
            raise HTTPException(404, "Dataset not found in this project.")
        return dataset

    @v1.get("/projects/{project_id}/datasets/{dataset_id}", tags=["experiments"])
    def dataset_get(
        project_id: str, dataset_id: str, svc: Svc, user: User,
        include_columns: bool = True,
    ) -> DatasetDetail:
        """Read a dataset; with include_columns=false the columns map is empty."""
        if not include_columns:
            accessible_project(svc, user, project_id)
            return DatasetDetail(dataset=dataset_metadata(svc, project_id, dataset_id), columns={})
        dataset, columns = stored_dataset(svc, user, project_id, dataset_id)
        return DatasetDetail(dataset=dataset, columns=columns)

    @v1.delete(
        "/projects/{project_id}/datasets/{dataset_id}", status_code=204, tags=["experiments"]
    )
    def dataset_delete(project_id: str, dataset_id: str, svc: Svc, user: User) -> None:
        """Delete a dataset. Refused (409) while stored predictions were made from it:
        they would lose the data that justifies them."""
        accessible_project(svc, user, project_id)
        try:
            deleted = svc.experiments.delete_dataset(project_id, dataset_id)
        except DatasetInUseError as exc:
            raise HTTPException(
                409, "This dataset has stored predictions made from it and cannot be deleted."
            ) from exc
        if not deleted:
            raise HTTPException(404, "Dataset not found in this project.")
        audit(svc, user.user_id, "dataset.delete", "dataset", "success",
              resource_id=dataset_id, project_id=project_id)

    @v1.post(
        "/projects/{project_id}/datasets/{dataset_id}/predictions", status_code=201,
        tags=["experiments"],
    )
    def prediction_create(
        project_id: str, dataset_id: str, body: StoredPredictionRequest, svc: Svc, user: User
    ) -> experiments.StoredRun:
        """Predict from a stored dataset and keep each prediction, frozen with a content
        hash at this moment, so that it can later be compared with an observation it
        could not have been adjusted to."""
        dataset, columns = stored_dataset(svc, user, project_id, dataset_id)
        if body.question:
            screen(svc, user, body.question, "prediction.create")
        data_version, active = active_model(svc, project_id, dataset_id)
        extra_rows = active_rows(svc, dataset, columns, active)
        applied = active_calibration(svc, project_id, dataset_id, data_version)
        try:
            run = experiments.predict_from_dataset(
                dataset, columns, query_points=body.query_points, models=body.models,
                test_fraction=body.test_fraction, interval_level=body.interval_level,
                seed=body.seed, question=body.question, created_by=user.user_id,
                extra_rows=extra_rows, data_version=data_version,
                training_sha256=active.training_sha256 if active else None,
                interval_factor=applied.factor if applied else 1.0,
                calibration_id=applied.id if applied else None,
            )
        except predictive.InsufficientDataError as exc:
            audit(svc, user.user_id, "prediction.create", "prediction", "refused",
                  project_id=project_id,
                  details={"reason": "insufficient_data", "dataset_id": dataset_id})
            raise HTTPException(
                422, {"reason": "insufficient_data", "message": str(exc)}
            ) from exc
        except predictive.PredictiveInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            svc.experiments.add_predictions(run.predictions, run.evaluation)
        except ValueError as exc:  # dataset or project deleted in between
            raise HTTPException(404, "Dataset not found in this project.") from exc
        audit(svc, user.user_id, "prediction.create", "prediction", "success",
              project_id=project_id,
              details={"dataset_id": dataset_id, "selected_model": run.report.selected_model,
                       "data_version": data_version,
                       "interval_factor": applied.factor if applied else 1.0,
                       "prediction_ids": [p.id for p in run.predictions],
                       "frozen_sha256": [p.frozen_sha256 for p in run.predictions]})
        return run

    @v1.get("/projects/{project_id}/predictions", tags=["experiments"])
    def prediction_list(
        project_id: str, svc: Svc, user: User,
        response: Response,
        dataset_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        newest_first: bool = False,
    ) -> list[Prediction]:
        """One page of stored predictions, oldest first unless ``newest_first``. The
        ``X-Total-Count`` header gives how many there are in all."""
        accessible_project(svc, user, project_id)
        response.headers["X-Total-Count"] = str(
            svc.experiments.count_predictions(project_id, dataset_id)
        )
        return svc.experiments.list_predictions(
            project_id, dataset_id, limit=limit, offset=offset, newest_first=newest_first
        )

    def stored_prediction(
        svc: Services, user: Principal, project_id: str, prediction_id: str
    ) -> tuple[Prediction, ModelEvaluation]:
        accessible_project(svc, user, project_id)
        found = svc.experiments.get_prediction(project_id, prediction_id)
        if found is None:
            raise HTTPException(404, "Prediction not found in this project.")
        return found

    @v1.get("/projects/{project_id}/predictions/{prediction_id}", tags=["experiments"])
    def prediction_get(
        project_id: str, prediction_id: str, svc: Svc, user: User,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> PredictionDetail:
        """A stored prediction with one page of its observations, oldest first.
        ``n_observations`` counts all of them."""
        prediction, evaluation = stored_prediction(svc, user, project_id, prediction_id)
        intact = prediction.is_intact()
        results = svc.experiments.list_results(project_id, prediction_id)
        return PredictionDetail(
            prediction=prediction, evaluation=evaluation, intact=intact,
            n_observations=len(results),
            observations=[
                ObservationView(result=result,
                                comparison=experiments.compare(prediction, result))
                for result in results[offset:offset + limit]
            ] if intact else [],
        )

    @v1.post(
        "/projects/{project_id}/predictions/{prediction_id}/observations", status_code=201,
        tags=["experiments"],
    )
    def observation_add(
        project_id: str, prediction_id: str, body: ObservationCreate, svc: Svc, user: User
    ) -> ObservationView:
        """Record an observed value for a stored prediction. The caller vouches for it
        (``authorized_by``). The unit must be convertible to the prediction's unit.
        Refused (409) if the stored prediction no longer matches its frozen hash."""
        prediction, _ = stored_prediction(svc, user, project_id, prediction_id)
        if not prediction.is_intact():
            audit(svc, user.user_id, "observation.add", "prediction", "refused",
                  resource_id=prediction_id, project_id=project_id,
                  details={"reason": "prediction_altered"})
            raise HTTPException(
                409, "The stored prediction was altered after it was frozen; it can no "
                     "longer be compared with observations."
            )
        try:
            result = experiments.make_result(
                prediction, value=body.value, unit=body.unit, observed_at=body.observed_at,
                authorized_by=user.user_id,
            )
            svc.experiments.add_result(result)
        except UnitError as exc:
            unit = prediction.central[prediction.output_variables[0]].unit
            raise HTTPException(422, f"{exc}. The prediction is in {unit}.") from exc
        except experiments.DatasetInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:  # prediction deleted in between
            raise HTTPException(404, "Prediction not found in this project.") from exc
        comparison = experiments.compare(prediction, result)
        audit(svc, user.user_id, "observation.add", "prediction", "success",
              resource_id=prediction_id, project_id=project_id,
              details={"result_id": result.id, "inside_interval": comparison.inside_interval,
                       "retrospective": comparison.retrospective})
        return ObservationView(result=result, comparison=comparison)

    @v1.get("/projects/{project_id}/prediction-assessment", tags=["experiments"])
    def prediction_assessment(
        project_id: str, svc: Svc, user: User,
        dataset_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> experiments.Assessment:
        """How the stored predictions of this project (optionally of one dataset) have
        fared against observations recorded after they were frozen."""
        accessible_project(svc, user, project_id)
        predictions = svc.experiments.list_predictions(project_id, dataset_id)
        return experiments.assess(predictions, svc.experiments.list_results(project_id))

    # ---- controlled model update -----------------------------------------------------

    def active_model(
        svc: Services, project_id: str, dataset_id: str
    ) -> tuple[int, ModelUpdate | None]:
        """Active data version of a dataset's model: 1 is the dataset alone."""
        latest = svc.experiments.list_activations(
            project_id, dataset_id, limit=1, newest_first=True,
        )
        activation = latest[0] if latest else None
        if activation is None or activation.update_id is None:
            return 1, None
        update = svc.experiments.get_model_update(project_id, activation.update_id)
        if update is None:
            raise HTTPException(409, "The active data version refers to a missing update.")
        return activation.model_version, update

    def usable_observations(
        svc: Services, dataset: ExperimentalDataset
    ) -> dict[str, model_updates.Row]:
        return model_updates.observation_rows(
            dataset, svc.experiments.list_predictions(dataset.project_id, dataset.id),
            svc.experiments.list_results(dataset.project_id),
        )

    def active_rows(
        svc: Services, dataset: ExperimentalDataset, columns: dict[str, list[float]],
        update: ModelUpdate | None,
    ) -> list[model_updates.Row]:
        if update is None:
            return []
        try:
            return model_updates.version_rows(
                dataset, columns, update, usable_observations(svc, dataset)
            )
        except model_updates.TrainingDataChangedError as exc:
            raise HTTPException(
                409, f"{exc}. Roll back to an earlier data version before predicting."
            ) from exc

    def owned_project(svc: Services, user: Principal, project_id: str, action: str) -> None:
        project = accessible_project(svc, user, project_id)
        if project.owner_id != user.user_id:
            audit(svc, user.user_id, action, "model_update", "denied", project_id=project_id)
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Only the project owner can decide this."
            )

    @v1.get("/projects/{project_id}/datasets/{dataset_id}/model", tags=["model-updates"])
    def model_state(
        project_id: str, dataset_id: str, svc: Svc, user: User,
        updates_limit: PageLimit = None, updates_offset: PageOffset = 0,
        history_limit: PageLimit = None, history_offset: PageOffset = 0,
    ) -> ModelState:
        """Read the active data version, with independent pages of updates and activations."""
        project = accessible_project(svc, user, project_id)
        dataset = dataset_metadata(svc, project_id, dataset_id)
        version, update = active_model(svc, project_id, dataset_id)
        in_use = set(update.result_ids) if update else set()
        pending = svc.experiments.list_model_updates(
            project_id, dataset_id, limit=1, update_status=ModelUpdateStatus.CANDIDATE,
        )
        return ModelState(
            active_version=version, active_update_id=update.id if update else None,
            n_training_rows=update.n_rows_after if update else dataset.n_rows,
            n_new_observations=sum(
                1 for i in usable_observations(svc, dataset) if i not in in_use
            ),
            min_new_observations=model_updates.MIN_NEW_OBSERVATIONS,
            is_owner=project.owner_id == user.user_id,
            next_version=svc.experiments.next_model_version(project_id, dataset_id),
            pending_update=pending[0] if pending else None,
            updates=svc.experiments.list_model_updates(
                project_id, dataset_id, limit=updates_limit, offset=updates_offset,
            ),
            history=svc.experiments.list_activations(
                project_id, dataset_id, limit=history_limit, offset=history_offset,
            ),
        )

    @v1.post(
        "/projects/{project_id}/datasets/{dataset_id}/model-updates", status_code=201,
        tags=["model-updates"],
    )
    def model_update_propose(
        project_id: str, dataset_id: str, body: ModelUpdateProposal, svc: Svc, user: User
    ) -> ModelUpdate:
        """Evaluate a candidate that adds the usable observations not yet in the active
        data version. Changes nothing until it is approved. Refused (422) with fewer
        than the minimum of new observations; 409 while another candidate is undecided."""
        dataset, columns = stored_dataset(svc, user, project_id, dataset_id)
        version, active = active_model(svc, project_id, dataset_id)
        active_rows(svc, dataset, columns, active)  # 409 if the active data changed

        def refuse(reason: str, message: str) -> HTTPException:
            audit(svc, user.user_id, "model_update.propose", "model_update", "refused",
                  project_id=project_id, details={"reason": reason, "dataset_id": dataset_id})
            return HTTPException(422, {"reason": reason, "message": message})

        try:
            candidate = model_updates.propose(
                dataset, columns, active_version=version, active_update=active,
                predictions=svc.experiments.list_predictions(project_id, dataset_id),
                results=svc.experiments.list_results(project_id),
                exclude=body.exclude_result_ids, seed=body.seed, proposed_by=user.user_id,
            )
        except model_updates.UpdateRefusedError as exc:
            raise refuse(exc.reason, str(exc)) from exc
        except predictive.InsufficientDataError as exc:
            raise refuse("insufficient_data", str(exc)) from exc
        except predictive.PredictiveInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            svc.experiments.add_model_update(candidate)
        except CandidateExistsError as exc:
            raise HTTPException(
                409, "This dataset already has a candidate waiting for a decision."
            ) from exc
        except ValueError as exc:
            raise HTTPException(404, "Dataset not found in this project.") from exc
        audit(svc, user.user_id, "model_update.propose", "model_update", "success",
              resource_id=candidate.id, project_id=project_id,
              details={"dataset_id": dataset_id, "base_version": version,
                       "n_new_observations": len(candidate.new_result_ids),
                       "training_sha256": candidate.training_sha256,
                       "verdict": candidate.comparison.verdict})
        return candidate

    @v1.post(
        "/projects/{project_id}/model-updates/{update_id}/decision", tags=["model-updates"]
    )
    def model_update_decide(
        project_id: str, update_id: str, body: ModelUpdateDecision, svc: Svc, user: User
    ) -> ModelUpdate:
        """Approve or reject a candidate, with a written reason. Only the project owner.
        Approval makes it the active data version for new predictions; predictions
        already stored are not touched."""
        owned_project(svc, user, project_id, "model_update.decide")
        screen(svc, user, body.reason, "model_update.decide")
        candidate = svc.experiments.get_model_update(project_id, update_id)
        if candidate is None:
            raise HTTPException(404, "Model update not found in this project.")
        version, _ = active_model(svc, project_id, candidate.dataset_id)
        try:
            decided, activation = model_updates.decide(
                candidate, approve=body.approve, reason=body.reason,
                decided_by=user.user_id, active_version=version,
                next_version=svc.experiments.next_model_version(project_id, candidate.dataset_id),
            )
            if activation is not None:  # the approved rows must still match their hash
                found = svc.experiments.get_dataset(project_id, candidate.dataset_id)
                if found is None:
                    raise HTTPException(404, "Dataset not found in this project.")
                model_updates.version_rows(
                    found[0], found[1], decided, usable_observations(svc, found[0])
                )
        except (model_updates.UpdateRefusedError,
                model_updates.TrainingDataChangedError) as exc:
            reason = getattr(exc, "reason", "training_data_changed")
            audit(svc, user.user_id, "model_update.decide", "model_update", "refused",
                  resource_id=update_id, project_id=project_id, details={"reason": reason})
            raise HTTPException(409, {"reason": reason, "message": str(exc)}) from exc
        if not svc.experiments.decide_model_update(decided, activation):
            raise HTTPException(409, {"reason": "already_decided",
                                      "message": "This update was decided meanwhile."})
        audit(svc, user.user_id, "model_update.decide", "model_update", "success",
              resource_id=update_id, project_id=project_id,
              details={"status": decided.status, "model_version": decided.model_version,
                       "dataset_id": decided.dataset_id, "reason": body.reason})
        return decided

    @v1.post(
        "/projects/{project_id}/datasets/{dataset_id}/model-rollback", status_code=201,
        tags=["model-updates"],
    )
    def model_rollback(
        project_id: str, dataset_id: str, body: ModelRollback, svc: Svc, user: User
    ) -> ModelActivation:
        """Make an earlier data version (1, or one approved before) the active one. Only
        the project owner. Nothing is deleted: the history keeps every step."""
        owned_project(svc, user, project_id, "model_update.rollback")
        screen(svc, user, body.reason, "model_update.rollback")
        dataset, _ = stored_dataset(svc, user, project_id, dataset_id)
        version, _ = active_model(svc, project_id, dataset_id)
        if body.to_version == version:
            raise HTTPException(409, f"Version {version} is already the active one.")
        target = svc.experiments.get_model_update_by_version(
            project_id, dataset_id, body.to_version,
        )
        if body.to_version != 1 and target is None:
            raise HTTPException(422, f"There is no approved data version {body.to_version}.")
        activation = model_updates.activation(
            dataset, model_version=body.to_version,
            update_id=target.id if target else None, kind=ActivationKind.ROLLBACK,
            by=user.user_id, reason=body.reason,
        )
        try:
            svc.experiments.add_activation(activation)
        except ValueError as exc:
            raise HTTPException(404, "Dataset not found in this project.") from exc
        audit(svc, user.user_id, "model_update.rollback", "model_update", "success",
              resource_id=target.id if target else None, project_id=project_id,
              details={"dataset_id": dataset_id, "from_version": version,
                       "to_version": body.to_version, "reason": body.reason})
        return activation

    @v1.get("/projects/{project_id}/datasets/{dataset_id}/monitoring", tags=["model-updates"])
    def dataset_monitoring(
        project_id: str, dataset_id: str, svc: Svc, user: User,
        limit: PageLimit = None, offset: PageOffset = 0,
    ) -> MonitoringReport:
        """Drift over time and an advisory interval factor, from observations recorded
        against predictions of the active data version. Changes nothing."""
        accessible_project(svc, user, project_id)
        dataset_metadata(svc, project_id, dataset_id)
        version, _ = active_model(svc, project_id, dataset_id)
        drift, calibration = monitor(svc, project_id, dataset_id, version)
        applied = active_calibration(svc, project_id, dataset_id, version)
        return MonitoringReport(
            data_version=version, drift=drift, calibration=calibration,
            applied_factor=applied.factor if applied else 1.0,
            applied_calibration_id=applied.id if applied else None,
            calibration_history=svc.experiments.list_interval_calibrations(
                project_id, dataset_id, limit=limit, offset=offset,
            ),
        )

    def monitor(
        svc: Services, project_id: str, dataset_id: str, version: int
    ) -> tuple[monitoring.DriftReport, monitoring.CalibrationReport]:
        """Both reports for the active version, always against the model's own
        intervals (an applied factor is divided out)."""
        predictions = {
            p.id: p for p in svc.experiments.list_predictions(project_id, dataset_id)
            if p.is_intact() and model_updates.data_version_of(p) == version
        }
        comparisons = [
            (r.observed_at, monitoring.unscaled(
                experiments.compare(predictions[r.prediction_id], r),
                model_updates.interval_factor_of(predictions[r.prediction_id]),
            ))
            for r in svc.experiments.list_results(project_id)
            if r.prediction_id in predictions
        ]
        drift = monitoring.drift(comparisons)
        return drift, monitoring.calibration(
            comparisons, drift_suspected=drift.drift_suspected
        )

    def active_calibration(
        svc: Services, project_id: str, dataset_id: str, version: int
    ) -> IntervalCalibration | None:
        latest = svc.experiments.list_interval_calibrations(
            project_id, dataset_id, limit=1, newest_first=True, version=version,
        )
        if not latest or latest[0].kind is CalibrationKind.WITHDRAW:
            return None
        return latest[0]

    def record_calibration(
        svc: Services, user: Principal, dataset: ExperimentalDataset, version: int,
        kind: CalibrationKind, factor: float, level: float | None, n: int, reason: str,
    ) -> IntervalCalibration:
        entry = IntervalCalibration(
            project_id=dataset.project_id, dataset_id=dataset.id, model_version=version,
            kind=kind, factor=factor, interval_level=level, n_observations=n,
            decided_by=user.user_id, reason=reason,
            provenance=Provenance(source="interval_calibration", created_by=user.user_id,
                                  method="split_conformal_scale",
                                  is_synthetic=dataset.is_synthetic),
        )
        try:
            svc.experiments.add_interval_calibration(entry)
        except ValueError as exc:
            raise HTTPException(404, "Dataset not found in this project.") from exc
        audit(svc, user.user_id, f"interval_calibration.{kind.value}", "interval_calibration",
              "success", resource_id=entry.id, project_id=dataset.project_id,
              details={"dataset_id": dataset.id, "data_version": version, "factor": factor,
                       "n_observations": n, "reason": reason})
        return entry

    @v1.post(
        "/projects/{project_id}/datasets/{dataset_id}/interval-calibration", status_code=201,
        tags=["model-updates"],
    )
    def interval_calibration_apply(
        project_id: str, dataset_id: str, body: CalibrationApply, svc: Svc, user: User
    ) -> IntervalCalibration:
        """Apply the current advisory factor to the intervals of new predictions of the
        active data version. Only the project owner, with a written reason. The caller
        states the factor it saw; if the estimate has changed since, nothing is applied
        (409). Refused (409) when no factor can be estimated. Stored predictions are
        not touched."""
        owned_project(svc, user, project_id, "interval_calibration.apply")
        screen(svc, user, body.reason, "interval_calibration.apply")
        dataset, _ = stored_dataset(svc, user, project_id, dataset_id)
        version, _ = active_model(svc, project_id, dataset_id)
        _, estimate = monitor(svc, project_id, dataset_id, version)
        if not estimate.assessed or estimate.factor is None:
            audit(svc, user.user_id, "interval_calibration.apply", "interval_calibration",
                  "refused", project_id=project_id, details={"dataset_id": dataset_id})
            raise HTTPException(409, {"reason": "not_estimable", "message": estimate.message})
        if not math.isclose(estimate.factor, body.expected_factor, rel_tol=1e-9):
            raise HTTPException(409, {
                "reason": "estimate_changed",
                "message": f"The estimate is now {estimate.factor:.6g}, not "
                           f"{body.expected_factor:.6g}. Review it and try again.",
            })
        return record_calibration(
            svc, user, dataset, version, CalibrationKind.APPLY, estimate.factor,
            estimate.interval_level, estimate.n, body.reason,
        )

    @v1.post(
        "/projects/{project_id}/datasets/{dataset_id}/interval-calibration/withdraw",
        status_code=201, tags=["model-updates"],
    )
    def interval_calibration_withdraw(
        project_id: str, dataset_id: str, body: CalibrationWithdraw, svc: Svc, user: User
    ) -> IntervalCalibration:
        """Stop applying the factor: new predictions get the model's own intervals
        again. Only the project owner. The history keeps both steps."""
        owned_project(svc, user, project_id, "interval_calibration.withdraw")
        screen(svc, user, body.reason, "interval_calibration.withdraw")
        dataset, _ = stored_dataset(svc, user, project_id, dataset_id)
        version, _ = active_model(svc, project_id, dataset_id)
        if active_calibration(svc, project_id, dataset_id, version) is None:
            raise HTTPException(409, "No interval factor is applied to this data version.")
        return record_calibration(
            svc, user, dataset, version, CalibrationKind.WITHDRAW, 1.0, None, 0, body.reason
        )

    @v1.get("/agents", tags=["agents"])
    def list_agents(svc: Svc, user: User) -> list[AgentSpec]:
        return svc.agents.list()

    @v1.post("/safety/screen", tags=["safety"])
    def safety_screen(body: TextIn, svc: Svc, user: User) -> SafetyAssessment:
        if len(body.text) > svc.settings.max_text_chars:
            raise HTTPException(413, "Text too long.")
        assessment = svc.safety.assess(body.text, body.stage)
        audit(svc, user.user_id, "safety.screen", "safety", "success",
              details={"decision": assessment.decision, "categories": assessment.categories})
        return assessment

    @v1.post("/intent/classify", tags=["orchestration"])
    def intent_classify(body: TextIn, svc: Svc, user: User) -> IntentClassification:
        screen(svc, user, body.text, "intent.classify")
        return classify(body.text)

    def literature_source(svc: Services, source: str) -> ScientificDataConnector:
        connector = svc.literature.get(source)
        if connector is None:
            raise HTTPException(
                404, f"Unknown literature source. Available: {', '.join(sorted(svc.literature))}."
            )
        return connector

    @v1.get("/literature/{source}/works/{identifier:path}", tags=["literature"])
    def literature_work(source: str, identifier: str, svc: Svc, user: User) -> ScientificDocument:
        """Look up one work. crossref: DOI. pubmed: PMID. europepmc: PMID, PMCID or DOI."""
        connector = literature_source(svc, source)
        try:
            document = connector.fetch(identifier)
        except InvalidIdentifierError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ConnectorUnavailableError as exc:
            audit(svc, user.user_id, "literature.fetch", source, "error")
            raise HTTPException(503, f"{source} could not be consulted: {exc}") from exc
        audit(svc, user.user_id, "literature.fetch", source,
              "success" if document else "not_found", resource_id=identifier[:300])
        if document is None:
            raise HTTPException(
                404, f"No such record in {source}. Absence from one source is not proof "
                     "that the work does not exist."
            )
        return document

    @v1.get("/literature/{source}/search", tags=["literature"])
    def literature_search(
        source: str, svc: Svc, user: User,
        q: Annotated[str, Query(min_length=3, max_length=300)],
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
    ) -> list[ScientificDocument]:
        connector = literature_source(svc, source)
        screen(svc, user, q, "literature.search")
        try:
            documents = connector.search(q, limit=limit)
        except ConnectorUnavailableError as exc:
            audit(svc, user.user_id, "literature.search", source, "error")
            raise HTTPException(503, f"{source} could not be consulted: {exc}") from exc
        audit(svc, user.user_id, "literature.search", source, "success",
              details={"results": len(documents)})
        return documents
    @v1.post("/references/verify", tags=["literature"])
    def references_verify(
        body: ReferenceVerifyRequest, svc: Svc, user: User
    ) -> ReferenceVerifyResponse:
        """Verify citations in order. Check DataCite when Crossref has no DOI record."""
        for reference in body.references:
            if reference.title:
                screen(svc, user, reference.title, "references.verify")
        results = [
            verify_reference(reference, svc.crossref, fallback=svc.datacite)
            if isinstance(reference, ReferenceInput) else verify_reference(reference, svc.pubmed)
            for reference in body.references
        ]
        summary: dict[str, int] = {}
        for result in results:
            summary[result.status] = summary.get(result.status, 0) + 1
        sources = {result.source for result in results}
        resource_type = next(iter(sources)) if len(sources) == 1 else "literature"
        audit(svc, user.user_id, "references.verify", resource_type, "success", details=summary)
        return ReferenceVerifyResponse(summary=summary, results=results)

    @v1.get("/rheology/models", tags=["biofabrication"])
    def rheology_models(user: User) -> list[dict[str, Any]]:
        return [
            {"name": m.name, "parameters": list(m.param_names), "units": list(m.param_units),
             "validity": m.validity}
            for m in rheology.MODELS.values()
        ]

    @v1.post("/rheology/fit", tags=["biofabrication"])
    def rheology_fit(body: RheologyFitRequest, svc: Svc, user: User) -> RheologyFitResponse:
        if len(body.shear_rate) > svc.settings.max_data_points:
            raise HTTPException(413, "Too many data points.")
        if (body.viscosity is None) == (body.shear_stress is None):
            raise HTTPException(
                422,
                "Provide exactly one of 'viscosity' or 'shear_stress'.",
            )
        try:
            gdot = to_si(body.shear_rate, body.shear_rate_unit, "shear_rate")
            if body.viscosity is not None:
                eta = to_si(body.viscosity, body.viscosity_unit, "viscosity")
            else:
                assert body.shear_stress is not None
                tau = to_si(body.shear_stress, body.shear_stress_unit, "stress")
                if tau.shape != gdot.shape:
                    raise rheology.RheologyInputError("arrays must have equal length")
                if (gdot <= 0).any():
                    raise rheology.RheologyInputError("shear rates must be strictly positive")
                eta = tau / gdot
            result = rheology.compare_models(gdot.tolist(), eta.tolist(), body.models)
        except (UnitError, rheology.RheologyInputError) as exc:
            raise HTTPException(422, str(exc)) from exc
        audit(svc, user.user_id, "rheology.fit", "computation", "success",
              details={"n_points": len(body.shear_rate), "best_model": result.best_model,
                       "is_synthetic": body.is_synthetic})
        return RheologyFitResponse(
            data_is_synthetic=body.is_synthetic, notes=body.notes, result=result
        )

    @v1.get("/predictive/models", tags=["predictive"])
    def predictive_models(user: User) -> list[dict[str, str]]:
        return [{"name": name, "description": MODEL_DESCRIPTIONS[name]} for name in MODEL_NAMES]

    @v1.post("/predictive/regression", tags=["predictive"])
    def predictive_regression(
        body: RegressionRequest, svc: Svc, user: User
    ) -> RegressionResponse:
        """Compare regression models on the submitted table, evaluate the chosen one on
        held-out rows and predict the requested points with intervals and an
        extrapolation label. Deterministic for a given seed; no language model involved.
        Refused (422, reason ``insufficient_data``) when the data cannot support a
        reliable prediction."""
        variables = [*body.inputs, body.output]
        n_rows = len(body.output.values)
        if n_rows * len(variables) > svc.settings.max_data_points:
            raise HTTPException(413, "Too many data points.")
        screen(svc, user, "\n".join([body.notes, *(v.name for v in variables),
                                     *sorted(set(body.groups or []))]),
               "predictive.regression")
        names = [v.name for v in body.inputs]
        if any(len(v.values) != n_rows for v in body.inputs):
            raise HTTPException(422, "Every variable needs the same number of values.")
        for index, point in enumerate(body.query_points):
            if set(point) != set(names):
                raise HTTPException(
                    422, f"query_points[{index}] must give exactly one value for each of {names}."
                )
        try:
            report = predictive.fit_and_predict(
                input_names=names, input_units=[v.unit for v in body.inputs],
                inputs=[[v.values[i] for v in body.inputs] for i in range(n_rows)],
                output_name=body.output.name, output_unit=body.output.unit,
                outputs=body.output.values,
                query_points=[[point[name] for name in names] for point in body.query_points],
                models=body.models, test_fraction=body.test_fraction,
                interval_level=body.interval_level, seed=body.seed,
                is_synthetic=body.is_synthetic, groups=body.groups, order=body.order,
            )
        except predictive.InsufficientDataError as exc:
            audit(svc, user.user_id, "predictive.regression", "computation", "refused",
                  details={"reason": "insufficient_data", "n_rows": n_rows})
            raise HTTPException(
                422, {"reason": "insufficient_data", "message": str(exc)}
            ) from exc
        except predictive.PredictiveInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        unknown_units = sorted({v.unit for v in variables if not is_known_unit(v.unit)})
        if unknown_units:
            report.warnings.append(
                f"Unit(s) {unknown_units} are not recognised by the unit engine: they were "
                "kept as labels and no dimensional check was possible."
            )
        audit(svc, user.user_id, "predictive.regression", "computation", "success",
              details={"n_rows": n_rows, "n_inputs": len(names),
                       "selected_model": report.selected_model,
                       "split": report.data.split.kind if report.data.split else None,
                       "content_sha256": report.data.content_sha256,
                       "n_predictions": len(report.predictions),
                       "is_synthetic": body.is_synthetic})
        return RegressionResponse(
            data_is_synthetic=body.is_synthetic, notes=body.notes, result=report
        )

    @v1.post("/flow/power-law-pipe", tags=["biofabrication"])
    def flow_power_law_pipe(
        body: PipeFlowRequest, svc: Svc, user: User
    ) -> pipe_flow.PipeFlowResult:
        try:
            result = pipe_flow.power_law_pipe_flow(
                flow_rate=scalar_to_si(body.flow_rate.value, body.flow_rate.unit, "flow_rate"),
                radius=scalar_to_si(body.radius.value, body.radius.unit, "length"),
                length=scalar_to_si(body.length.value, body.length.unit, "length"),
                consistency_k=body.consistency_k_si,
                flow_index_n=body.flow_index_n,
                density=None if body.density is None
                else scalar_to_si(body.density.value, body.density.unit, "density"),
            )
        except ValueError as exc:  # UnitError is a ValueError
            raise HTTPException(422, str(exc)) from exc
        audit(svc, user.user_id, "flow.power_law_pipe", "computation", "success")
        return result

    @v1.post("/simulations/heat-diffusion", tags=["simulation"])
    def simulate_heat_diffusion(
        body: heat_diffusion.HeatDiffusionRequest, svc: Svc, user: User
    ) -> heat_diffusion.HeatDiffusionResult:
        try:
            result = heat_diffusion.solve(body)
        except (UnitError, heat_diffusion.HeatDiffusionInputError) as exc:
            raise HTTPException(422, str(exc)) from exc
        audit(svc, user.user_id, "simulation.heat_diffusion", "computation", "success",
              details={"cells": len(body.initial_temperature), "snapshots": body.snapshots,
                       "energy_conserved": result.conservation_check.passed})
        return result

    @v1.get("/audit", tags=["audit"])
    def read_audit(svc: Svc, user: User, limit: int = 100) -> list[AuditEvent]:
        if not user.is_admin:
            audit(svc, user.user_id, "audit.read", "audit", "denied")
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required.")
        return svc.audit.read(limit=max(1, min(limit, 1000)))

    @v1.get("/audit/verify", tags=["audit"])
    def verify_audit(svc: Svc, user: User) -> AuditVerification:
        if not user.is_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required.")
        intact, count, broken = svc.audit.verify()
        return AuditVerification(intact=intact, events_checked=count, first_broken_index=broken)

    app.include_router(v1)
    return app
