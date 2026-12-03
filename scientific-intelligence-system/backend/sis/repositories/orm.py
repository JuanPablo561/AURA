"""SQLAlchemy tables (PostgreSQL). Schema changes go through Alembic migrations only;
`tests/integration/test_persistence.py` fails if these models and the migrations drift."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[str] = mapped_column(String(200), index=True)
    archived: Mapped[bool] = mapped_column(Boolean)
    domain_tags: Mapped[list[str]] = mapped_column(JSONB)
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)

    members: Mapped[list["ProjectMemberRow"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="ProjectMemberRow.position"
    )


class ProjectMemberRow(Base):
    """One row per (project, member) so access checks are indexed SQL, not JSON scans."""

    __tablename__ = "project_members"

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(String(200), primary_key=True, index=True)
    position: Mapped[int] = mapped_column(Integer)


class DocumentRow(Base):
    """One row per work, shared across projects and deduplicated by ``identifier_key``."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    identifier_key: Mapped[str] = mapped_column(String(400), unique=True)
    schema_version: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[list[str]] = mapped_column(JSONB)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    journal: Mapped[str | None] = mapped_column(Text, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pmid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pmcid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_connector: Mapped[str] = mapped_column(String(64))
    publication_type: Mapped[str] = mapped_column(String(32))
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    license: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)


class DocumentIdentifierRow(Base):
    """Every identifier of a document ("doi:…", "pmid:…", "pmcid:…"). The primary key makes
    it impossible for two documents to claim the same identifier."""

    __tablename__ = "document_identifiers"

    key: Mapped[str] = mapped_column(String(400), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )


class ProjectDocumentRow(Base):
    """Library membership. Access to a document goes through a project the user can open."""

    __tablename__ = "project_documents"

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    document_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    added_by: Mapped[str] = mapped_column(String(200))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FlowTaskRow(Base):
    __tablename__ = "literature_tasks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    lock_id: Mapped[int] = mapped_column("worker_id", BigInteger)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)


class DocumentFragmentRow(Base):
    """One full-text passage of an ingested document, in article order."""

    __tablename__ = "document_fragments"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "position", name="document_fragments_document_id_position_key"
        ),
        Index("ix_document_fragments_excerpt_tsv", "excerpt_tsv", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("documents.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    identifier: Mapped[str] = mapped_column(String(400))
    excerpt: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_notes: Mapped[list[str]] = mapped_column(JSONB)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Maintained by PostgreSQL from ``excerpt``; never written by the application.
    excerpt_tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english'::regconfig, excerpt)", persisted=True),
        nullable=True,
    )
