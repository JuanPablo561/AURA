"""Abstract interfaces. Modules depend on these, never on concrete implementations.

Naming note: the *contract* ``PredictiveModel`` is the registry descriptor; the executable
interface is ``PredictiveModelInterface`` to avoid a name clash (see docs/adr/0003).
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from sis.contracts import (
    AgentRequest,
    AgentResponse,
    AgentSpec,
    ExperimentalDataset,
    ExperimentalResult,
    IntervalCalibration,
    ModelActivation,
    ModelEvaluation,
    ModelUpdate,
    ModelUpdateStatus,
    Prediction,
    PredictiveModel,
    ProjectLibraryEntry,
    ResearchProject,
    SafetyAssessment,
    SafetyStage,
    ScientificDocument,
    ScientificEvidence,
    SimulationRequest,
    SimulationResult,
    UncertaintyEstimate,
    ValidationReport,
)


class LLMProvider(ABC):
    """Provider-agnostic language model access. Never used for deterministic maths."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def complete(
        self, system: str, messages: Sequence[dict[str, str]], *, max_tokens: int
    ) -> str: ...

    @abstractmethod
    def complete_structured(
        self,
        system: str,
        messages: Sequence[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_tokens: int,
    ) -> dict[str, Any]: ...


class EmbeddingProvider(ABC):
    @property
    @abstractmethod
    def dimension(self) -> int: ...

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class ScientificDataConnector(ABC):
    """Official-API connector to a literature or data source."""

    @property
    @abstractmethod
    def source_name(self) -> str: ...

    @abstractmethod
    def search(self, query: str, *, limit: int) -> list[ScientificDocument]: ...

    @abstractmethod
    def fetch(self, identifier: str) -> ScientificDocument | None:
        """Return None when the identifier does not exist. Never fabricate a record."""


class RetrievalEngine(ABC):
    @abstractmethod
    def index(self, project_id: str, documents: Sequence[ScientificDocument]) -> int: ...

    @abstractmethod
    def retrieve(self, project_id: str, query: str, *, k: int) -> list[ScientificEvidence]: ...


class ScientificAgent(ABC):
    @property
    @abstractmethod
    def spec(self) -> AgentSpec: ...

    @abstractmethod
    def run(self, request: AgentRequest) -> AgentResponse: ...


class PredictiveModelInterface(ABC):
    @property
    @abstractmethod
    def descriptor(self) -> PredictiveModel: ...

    @abstractmethod
    def fit(self, inputs: Sequence[Sequence[float]], outputs: Sequence[float]) -> None: ...

    @abstractmethod
    def predict(
        self, inputs: Sequence[Sequence[float]]
    ) -> tuple[list[float], list[UncertaintyEstimate] | None]:
        """Return central values and, only if the model can compute it, uncertainty."""

    @abstractmethod
    def in_validity_domain(self, inputs: Sequence[float]) -> bool: ...


class SimulationBackend(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def software_versions(self) -> dict[str, str]: ...

    @abstractmethod
    def run(self, request: SimulationRequest) -> SimulationResult: ...


class ValidationEngine(ABC):
    @abstractmethod
    def validate(self, target_type: str, target: Any) -> ValidationReport: ...


class MemoryRepository(ABC):
    """Project-scoped persistence. Implementations must enforce project isolation."""

    @abstractmethod
    def add_project(self, project: ResearchProject) -> ResearchProject: ...

    @abstractmethod
    def get_project(self, project_id: str) -> ResearchProject | None: ...

    @abstractmethod
    def list_projects_for(self, user_id: str) -> list[ResearchProject]: ...

    @abstractmethod
    def rename_project(self, project_id: str, owner_id: str, name: str) -> ResearchProject | None:
        """Rename an owned project atomically. An identical name leaves its version intact."""

    @abstractmethod
    def delete_project(self, project_id: str) -> bool:
        """Delete a project, its memberships and its library entries. Documents and their
        fragments are shared between projects and are NOT deleted. Returns False if the
        project does not exist. Irreversible."""

    @abstractmethod
    def save_document(
        self, project_id: str, document: ScientificDocument, added_by: str
    ) -> tuple[ProjectLibraryEntry, bool]:
        """Save a document into a project's library. Documents are deduplicated by
        identifier (DOI, else PMID, else PMCID): saving a known one refreshes its metadata
        and keeps its id. Returns the entry and whether it was newly added to this project.
        Raises ValueError if the project does not exist. Callers check access first."""

    @abstractmethod
    def list_documents(self, project_id: str) -> list[ProjectLibraryEntry]: ...

    @abstractmethod
    def remove_document(self, project_id: str, document_id: str) -> bool:
        """Unlink a document from a project. Returns False if it was not in the library."""

    @abstractmethod
    def get_library_entry(self, project_id: str, document_id: str) -> ProjectLibraryEntry | None:
        """The document as held in this project's library, or None if it is not in it."""

    @abstractmethod
    def replace_fragments(self, document_id: str, fragments: Sequence[ScientificEvidence]) -> int:
        """Atomically replace all full-text fragments of a document, keeping their order.
        Returns how many were stored. Raises ValueError if the document does not exist."""

    @abstractmethod
    def list_fragments(
        self, document_id: str, *, limit: int, offset: int = 0
    ) -> list[ScientificEvidence]:
        """Fragments in article order. Callers check library access first."""

    @abstractmethod
    def count_fragments(self, document_id: str) -> int: ...

    @abstractmethod
    def search_fragments(
        self, project_id: str, query: str, *, limit: int
    ) -> list[ScientificEvidence]:
        """Lexical search over the fragments of the documents in ONE project's library,
        best first, with ``relevance_score`` in [0, 1) set on each result. Fragments that
        share no term with the query are never returned. Implementations must apply the
        project restriction inside the search itself, not by filtering afterwards."""


class DatasetInUseError(ValueError):
    """A dataset that stored predictions were made from cannot be deleted."""


class CandidateExistsError(ValueError):
    """The dataset already has a model update waiting for a decision."""


class ExperimentRepository(ABC):
    """Project-scoped store of datasets, frozen predictions and observed results.
    Every read takes the project id and must never return another project's rows.
    Stored predictions are immutable: there is no update method on purpose."""

    @abstractmethod
    def add_dataset(
        self, dataset: ExperimentalDataset, columns: dict[str, list[float]]
    ) -> tuple[ExperimentalDataset, bool]:
        """Store a dataset with its values. A table with the same content hash already in
        the project is returned instead (second element False). Raises ValueError if the
        project does not exist."""

    @abstractmethod
    def list_datasets(
        self, project_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ExperimentalDataset]: ...

    @abstractmethod
    def get_dataset_metadata(
        self, project_id: str, dataset_id: str,
    ) -> ExperimentalDataset | None: ...

    @abstractmethod
    def get_dataset(
        self, project_id: str, dataset_id: str
    ) -> tuple[ExperimentalDataset, dict[str, list[float]]] | None: ...

    @abstractmethod
    def delete_dataset(self, project_id: str, dataset_id: str) -> bool:
        """False if absent. Raises DatasetInUseError when predictions refer to it."""

    @abstractmethod
    def add_predictions(
        self, predictions: Sequence[Prediction], evaluation: ModelEvaluation
    ) -> None:
        """Store frozen predictions of one run together with that run's evaluation."""

    @abstractmethod
    def list_predictions(
        self, project_id: str, dataset_id: str | None = None, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[Prediction]:
        """Oldest first unless ``newest_first``; everything unless ``limit`` is given."""

    @abstractmethod
    def count_predictions(self, project_id: str, dataset_id: str | None = None) -> int: ...

    @abstractmethod
    def get_prediction(
        self, project_id: str, prediction_id: str
    ) -> tuple[Prediction, ModelEvaluation] | None: ...

    @abstractmethod
    def add_result(self, result: ExperimentalResult) -> None: ...

    @abstractmethod
    def list_results(
        self, project_id: str, prediction_id: str | None = None
    ) -> list[ExperimentalResult]: ...

    @abstractmethod
    def add_model_update(self, update: ModelUpdate) -> None:
        """Store a candidate. Raises CandidateExistsError while the dataset has an
        undecided one, ValueError if the dataset does not exist."""

    @abstractmethod
    def get_model_update(self, project_id: str, update_id: str) -> ModelUpdate | None: ...

    @abstractmethod
    def list_model_updates(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0,
        update_status: ModelUpdateStatus | None = None,
    ) -> list[ModelUpdate]: ...

    @abstractmethod
    def next_model_version(self, project_id: str, dataset_id: str) -> int:
        """One higher than the highest approved data version, or 2 for a fresh dataset."""

    @abstractmethod
    def get_model_update_by_version(
        self, project_id: str, dataset_id: str, version: int,
    ) -> ModelUpdate | None: ...

    @abstractmethod
    def decide_model_update(
        self, update: ModelUpdate, activation: ModelActivation | None
    ) -> bool:
        """Replace a stored candidate by its decided form and, on approval, record the
        activation, as one step. False (nothing written) if it is no longer a
        candidate."""

    @abstractmethod
    def add_activation(self, activation: ModelActivation) -> None: ...

    @abstractmethod
    def list_activations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ModelActivation]:
        """Oldest first by default. The latest entry is the active version."""

    @abstractmethod
    def add_interval_calibration(self, calibration: IntervalCalibration) -> None:
        """Append to the history. Raises ValueError if the dataset does not exist."""

    @abstractmethod
    def list_interval_calibrations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
        version: int | None = None,
    ) -> list[IntervalCalibration]:
        """Oldest first by default, across all data versions unless filtered."""

    @abstractmethod
    def forget_project(self, project_id: str) -> None:
        """Drop everything held for a deleted project (a no-op where the database
        cascades)."""


class SafetyPolicy(ABC):
    """Independent, mandatory control. Not an LLM persona."""

    @property
    @abstractmethod
    def policy_id(self) -> str: ...

    @property
    @abstractmethod
    def version(self) -> str: ...

    @abstractmethod
    def assess(self, text: str, stage: SafetyStage) -> SafetyAssessment: ...
