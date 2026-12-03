"""PostgreSQL implementation of the MemoryRepository port (projects, project libraries)."""

from collections.abc import Sequence
from datetime import UTC
from typing import Any

from sqlalchemy import Engine, Text, cast, delete, exists, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from sis.contracts import (
    ProjectLibraryEntry,
    ResearchProject,
    ScientificDocument,
    ScientificEvidence,
)
from sis.contracts.base import utcnow
from sis.interfaces import MemoryRepository
from sis.repositories.documents import identifier_key, identifier_keys, merge
from sis.repositories.orm import (
    DocumentFragmentRow,
    DocumentIdentifierRow,
    DocumentRow,
    ProjectDocumentRow,
    ProjectMemberRow,
    ProjectRow,
)

_DOCUMENT_COLUMNS = (
    "schema_version", "version", "created_at", "updated_at", "title", "authors", "year",
    "journal", "doi", "pmid", "pmcid", "source_connector", "publication_type", "abstract",
    "license",
)


def _document_values(document: ScientificDocument) -> dict[str, object]:
    data = document.model_dump(mode="json")
    values: dict[str, object] = {name: data[name] for name in _DOCUMENT_COLUMNS}
    values.update(
        created_at=document.created_at, updated_at=document.updated_at,
        provenance=data["provenance"],
    )
    return values


def _to_document(row: DocumentRow) -> ScientificDocument:
    values: dict[str, object] = {name: getattr(row, name) for name in _DOCUMENT_COLUMNS}
    values.update(
        id=row.id, provenance=row.provenance,
        created_at=row.created_at.astimezone(UTC), updated_at=row.updated_at.astimezone(UTC),
    )
    return ScientificDocument.model_validate(values)


def _to_fragment(row: DocumentFragmentRow) -> ScientificEvidence:
    return ScientificEvidence.model_validate(
        {
            "id": row.id, "schema_version": row.schema_version, "version": row.version,
            "created_at": row.created_at.astimezone(UTC),
            "updated_at": row.updated_at.astimezone(UTC),
            "document_id": row.document_id, "identifier": row.identifier,
            "excerpt": row.excerpt, "location": row.location,
            "retrieved_at": row.retrieved_at.astimezone(UTC),
            "relevance_score": row.relevance_score, "quality_notes": row.quality_notes,
            "provenance": row.provenance,
        }
    )


def _to_row(project: ResearchProject) -> ProjectRow:
    data = project.model_dump(mode="json")
    return ProjectRow(
        id=project.id,
        schema_version=project.schema_version,
        version=project.version,
        created_at=project.created_at,
        updated_at=project.updated_at,
        name=project.name,
        description=project.description,
        owner_id=project.owner_id,
        archived=project.archived,
        domain_tags=data["domain_tags"],
        budget=data["budget"],
        provenance=data["provenance"],
        members=[
            ProjectMemberRow(user_id=user_id, position=position)
            for position, user_id in enumerate(project.member_ids)
        ],
    )


def _to_contract(row: ProjectRow) -> ResearchProject:
    # Re-validated on the way out: a row that no longer satisfies the contract is an error,
    # not something to pass along silently.
    return ResearchProject.model_validate(
        {
            "id": row.id,
            "schema_version": row.schema_version,
            "version": row.version,
            # timestamptz comes back in the session's time zone; contracts are always UTC.
            "created_at": row.created_at.astimezone(UTC),
            "updated_at": row.updated_at.astimezone(UTC),
            "name": row.name,
            "description": row.description,
            "owner_id": row.owner_id,
            "archived": row.archived,
            "domain_tags": row.domain_tags,
            "budget": row.budget,
            "provenance": row.provenance,
            "member_ids": [member.user_id for member in row.members],
        }
    )


class SqlRepository(MemoryRepository):
    def __init__(self, engine: Engine) -> None:
        self._sessions: sessionmaker[Session] = sessionmaker(engine, expire_on_commit=False)

    def add_project(self, project: ResearchProject) -> ResearchProject:
        try:
            with self._sessions.begin() as session:
                session.add(_to_row(project))
        except IntegrityError as exc:
            raise ValueError(f"project {project.id} already exists") from exc
        return project

    def get_project(self, project_id: str) -> ResearchProject | None:
        with self._sessions() as session:
            row = session.get(ProjectRow, project_id)
            return _to_contract(row) if row is not None else None

    def list_projects_for(self, user_id: str) -> list[ResearchProject]:
        # Isolation is enforced in the query itself: rows of other users never leave the DB.
        is_member = exists().where(
            ProjectMemberRow.project_id == ProjectRow.id, ProjectMemberRow.user_id == user_id
        )
        statement = (
            select(ProjectRow)
            .where(or_(ProjectRow.owner_id == user_id, is_member))
            .order_by(ProjectRow.created_at, ProjectRow.id)
        )
        with self._sessions() as session:
            return [_to_contract(row) for row in session.scalars(statement)]

    def rename_project(self, project_id: str, owner_id: str, name: str) -> ResearchProject | None:
        statement = (
            select(ProjectRow)
            .where(ProjectRow.id == project_id, ProjectRow.owner_id == owner_id)
            .with_for_update(of=ProjectRow)
        )
        with self._sessions.begin() as session:
            row = session.scalar(statement)
            if row is None:
                return None
            if row.name != name:
                row.name = name
                row.version += 1
                row.updated_at = utcnow()
            return _to_contract(row)

    def delete_project(self, project_id: str) -> bool:
        # Memberships and library entries go with the project (ON DELETE CASCADE).
        # Documents and fragments are shared between projects and stay.
        with self._sessions.begin() as session:
            result = session.execute(delete(ProjectRow).where(ProjectRow.id == project_id))
            return bool(result.rowcount)  # type: ignore[attr-defined]

    def save_document(
        self, project_id: str, document: ScientificDocument, added_by: str
    ) -> tuple[ProjectLibraryEntry, bool]:
        try:
            return self._save_document(project_id, document, added_by)
        except IntegrityError:
            # Lost a race with a concurrent save of the same work: the row now exists.
            return self._save_document(project_id, document, added_by)

    def _save_document(
        self, project_id: str, document: ScientificDocument, added_by: str
    ) -> tuple[ProjectLibraryEntry, bool]:
        with self._sessions.begin() as session:
            if session.get(ProjectRow, project_id) is None:
                raise ValueError(f"project {project_id} does not exist")
            # The same work is recognised through ANY shared identifier; if several stored
            # documents match (see repositories/documents.py), the oldest one is used.
            row = session.scalar(
                select(DocumentRow)
                .join(DocumentIdentifierRow, DocumentIdentifierRow.document_id == DocumentRow.id)
                .where(DocumentIdentifierRow.key.in_(identifier_keys(document)))
                .order_by(DocumentRow.created_at, DocumentRow.id)
                .limit(1)
                .with_for_update(of=DocumentRow)
            )
            if row is None:
                stored = document
                row = DocumentRow(
                    id=stored.id, identifier_key=identifier_key(stored),
                    **_document_values(stored),
                )
                session.add(row)
                session.flush()
            else:
                stored = merge(_to_document(row), document)
                for name, value in _document_values(stored).items():
                    setattr(row, name, value)
            for key in identifier_keys(stored):
                if session.get(DocumentIdentifierRow, key) is None:
                    session.add(DocumentIdentifierRow(key=key, document_id=row.id))
            session.flush()
            link = session.get(ProjectDocumentRow, (project_id, row.id))
            created = link is None
            if link is None:
                link = ProjectDocumentRow(
                    project_id=project_id, document_id=row.id, added_by=added_by,
                    added_at=utcnow(),
                )
                session.add(link)
            entry = ProjectLibraryEntry(
                project_id=project_id, document=stored, added_by=link.added_by,
                added_at=link.added_at.astimezone(UTC),
            )
        return entry, created

    def list_documents(self, project_id: str) -> list[ProjectLibraryEntry]:
        statement = (
            select(ProjectDocumentRow, DocumentRow)
            .join(DocumentRow, DocumentRow.id == ProjectDocumentRow.document_id)
            .where(ProjectDocumentRow.project_id == project_id)
            .order_by(ProjectDocumentRow.added_at, DocumentRow.id)
        )
        with self._sessions() as session:
            return [
                ProjectLibraryEntry(
                    project_id=project_id, document=_to_document(document),
                    added_by=link.added_by, added_at=link.added_at.astimezone(UTC),
                )
                for link, document in session.execute(statement)
            ]

    def remove_document(self, project_id: str, document_id: str) -> bool:
        with self._sessions.begin() as session:
            link = session.get(ProjectDocumentRow, (project_id, document_id))
            if link is None:
                return False
            session.delete(link)
            return True

    def get_library_entry(self, project_id: str, document_id: str) -> ProjectLibraryEntry | None:
        with self._sessions() as session:
            link = session.get(ProjectDocumentRow, (project_id, document_id))
            row = session.get(DocumentRow, document_id) if link is not None else None
            if link is None or row is None:
                return None
            return ProjectLibraryEntry(
                project_id=project_id, document=_to_document(row), added_by=link.added_by,
                added_at=link.added_at.astimezone(UTC),
            )

    def replace_fragments(self, document_id: str, fragments: Sequence[ScientificEvidence]) -> int:
        with self._sessions.begin() as session:
            # Locking the document serialises concurrent ingestions of the same work.
            document = session.scalar(
                select(DocumentRow).where(DocumentRow.id == document_id).with_for_update()
            )
            if document is None:
                raise ValueError(f"document {document_id} does not exist")
            session.execute(
                delete(DocumentFragmentRow).where(DocumentFragmentRow.document_id == document_id)
            )
            session.flush()
            for position, fragment in enumerate(fragments):
                data = fragment.model_dump(mode="json")
                session.add(
                    DocumentFragmentRow(
                        id=fragment.id, document_id=document_id, position=position,
                        schema_version=fragment.schema_version, version=fragment.version,
                        created_at=fragment.created_at, updated_at=fragment.updated_at,
                        identifier=fragment.identifier, excerpt=fragment.excerpt,
                        location=fragment.location, retrieved_at=fragment.retrieved_at,
                        relevance_score=fragment.relevance_score,
                        quality_notes=data["quality_notes"], provenance=data["provenance"],
                    )
                )
        return len(fragments)

    def list_fragments(
        self, document_id: str, *, limit: int, offset: int = 0
    ) -> list[ScientificEvidence]:
        statement = (
            select(DocumentFragmentRow)
            .where(DocumentFragmentRow.document_id == document_id)
            .order_by(DocumentFragmentRow.position)
            .limit(limit)
            .offset(offset)
        )
        with self._sessions() as session:
            return [_to_fragment(row) for row in session.scalars(statement)]

    def count_fragments(self, document_id: str) -> int:
        statement = select(func.count()).select_from(DocumentFragmentRow).where(
            DocumentFragmentRow.document_id == document_id
        )
        with self._sessions() as session:
            return int(session.scalar(statement) or 0)

    def search_fragments(
        self, project_id: str, query: str, *, limit: int
    ) -> list[ScientificEvidence]:
        config: ColumnElement[Any] = literal_column("'english'::regconfig")
        # plainto_tsquery parses free text safely (no query syntax is interpreted) but
        # requires ALL terms; its "&" are turned into "|" so that any term can match and
        # cover-density ranking orders fragments by how many terms occur and how close.
        any_term = cast(
            func.replace(cast(func.plainto_tsquery(config, query), Text), "&", "|"), TSQUERY
        )
        score = func.ts_rank_cd(DocumentFragmentRow.excerpt_tsv, any_term, 32).label("score")
        statement = (
            select(DocumentFragmentRow, score)
            # Isolation inside the search: only fragments of this project's library.
            .join(
                ProjectDocumentRow,
                ProjectDocumentRow.document_id == DocumentFragmentRow.document_id,
            )
            .where(
                ProjectDocumentRow.project_id == project_id,
                DocumentFragmentRow.excerpt_tsv.op("@@")(any_term),
            )
            .order_by(score.desc(), DocumentFragmentRow.document_id, DocumentFragmentRow.position)
            .limit(limit)
        )
        with self._sessions() as session:
            return [
                _to_fragment(row).model_copy(update={"relevance_score": round(float(rank), 6)})
                for row, rank in session.execute(statement)
            ]
