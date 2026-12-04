"""In-memory repository: volatile, for zero-setup runs and tests. Same port and same
deduplication rules as the PostgreSQL implementation."""

import threading
from collections.abc import Sequence

from sis.contracts import (
    ProjectLibraryEntry,
    ResearchProject,
    ScientificDocument,
    ScientificEvidence,
)
from sis.contracts.base import utcnow
from sis.interfaces import MemoryRepository
from sis.repositories.documents import identifier_keys, merge
from sis.repositories.lexical import bm25_scores


class InMemoryRepository(MemoryRepository):
    def __init__(self) -> None:
        self._projects: dict[str, ResearchProject] = {}
        self._documents: dict[str, ScientificDocument] = {}  # document id -> document
        self._identifiers: dict[str, str] = {}  # identifier key -> document id
        self._library: dict[str, dict[str, ProjectLibraryEntry]] = {}  # project -> doc id
        self._fragments: dict[str, list[ScientificEvidence]] = {}  # document id -> ordered
        self._lock = threading.Lock()

    def add_project(self, project: ResearchProject) -> ResearchProject:
        with self._lock:
            if project.id in self._projects:
                raise ValueError(f"project {project.id} already exists")
            self._projects[project.id] = project
        return project

    def get_project(self, project_id: str) -> ResearchProject | None:
        return self._projects.get(project_id)

    def list_projects_for(self, user_id: str) -> list[ResearchProject]:
        return [p for p in self._projects.values() if p.can_access(user_id)]

    def rename_project(self, project_id: str, owner_id: str, name: str) -> ResearchProject | None:
        with self._lock:
            project = self._projects.get(project_id)
            if project is None or project.owner_id != owner_id:
                return None
            if project.name == name:
                return project
            renamed = project.model_copy(update={
                "name": name, "version": project.version + 1, "updated_at": utcnow(),
            })
            self._projects[project_id] = renamed
            return renamed

    def delete_project(self, project_id: str) -> bool:
        with self._lock:
            self._library.pop(project_id, None)
            return self._projects.pop(project_id, None) is not None

    def _find(self, document: ScientificDocument) -> ScientificDocument | None:
        matches = {
            self._identifiers[key] for key in identifier_keys(document) if key in self._identifiers
        }
        candidates = sorted(
            (self._documents[i] for i in matches), key=lambda d: (d.created_at, d.id)
        )
        return candidates[0] if candidates else None

    def save_document(
        self, project_id: str, document: ScientificDocument, added_by: str
    ) -> tuple[ProjectLibraryEntry, bool]:
        with self._lock:
            if project_id not in self._projects:
                raise ValueError(f"project {project_id} does not exist")
            existing = self._find(document)
            stored = merge(existing, document) if existing is not None else document
            self._documents[stored.id] = stored
            for key in identifier_keys(stored):
                self._identifiers.setdefault(key, stored.id)
            shelf = self._library.setdefault(project_id, {})
            entry = shelf.get(stored.id)
            created = entry is None
            if entry is None:
                entry = ProjectLibraryEntry(
                    project_id=project_id, document=stored, added_by=added_by
                )
            shelf[stored.id] = entry
            return entry.model_copy(update={"document": stored}), created

    def list_documents(self, project_id: str) -> list[ProjectLibraryEntry]:
        with self._lock:
            entries = [
                entry.model_copy(update={"document": self._documents[document_id]})
                for document_id, entry in self._library.get(project_id, {}).items()
            ]
        return sorted(entries, key=lambda e: (e.added_at, e.document.id))

    def remove_document(self, project_id: str, document_id: str) -> bool:
        with self._lock:
            return self._library.get(project_id, {}).pop(document_id, None) is not None

    def get_library_entry(self, project_id: str, document_id: str) -> ProjectLibraryEntry | None:
        with self._lock:
            entry = self._library.get(project_id, {}).get(document_id)
            if entry is None:
                return None
            return entry.model_copy(update={"document": self._documents[document_id]})

    def replace_fragments(self, document_id: str, fragments: Sequence[ScientificEvidence]) -> int:
        with self._lock:
            if document_id not in self._documents:
                raise ValueError(f"document {document_id} does not exist")
            self._fragments[document_id] = list(fragments)
            return len(fragments)

    def list_fragments(
        self, document_id: str, *, limit: int, offset: int = 0
    ) -> list[ScientificEvidence]:
        with self._lock:
            return self._fragments.get(document_id, [])[offset:offset + limit]

    def count_fragments(self, document_id: str) -> int:
        with self._lock:
            return len(self._fragments.get(document_id, []))

    def search_fragments(
        self, project_id: str, query: str, *, limit: int
    ) -> list[ScientificEvidence]:
        with self._lock:
            # The corpus is built from this project's library only.
            corpus = [
                (document_id, position, fragment)
                for document_id in sorted(self._library.get(project_id, {}))
                for position, fragment in enumerate(self._fragments.get(document_id, []))
            ]
        scores = bm25_scores(query, [fragment.excerpt for _, _, fragment in corpus])
        ranked = sorted(
            (item for item in zip(scores, corpus, strict=True) if item[0] > 0),
            key=lambda item: (-item[0], item[1][0], item[1][1]),
        )
        return [
            fragment.model_copy(update={"relevance_score": round(score, 6)})
            for score, (_, _, fragment) in ranked[:limit]
        ]
