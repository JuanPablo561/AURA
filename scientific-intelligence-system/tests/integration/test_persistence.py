"""PostgreSQL persistence, exercised against a real server (no mocks)."""

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from sis.api.app import create_app
from sis.contracts import Budget, Provenance, ResearchProject
from sis.repositories.database import (
    SchemaOutOfDateError,
    downgrade,
    make_engine,
    schema_revisions,
    upgrade,
)
from sis.repositories.orm import Base
from sis.repositories.sql import SqlRepository
from tests.conftest import BOB, CAROL, make_settings


def _project(owner: str = "bob", **extra: object) -> ResearchProject:
    return ResearchProject(
        name="GelMA printability",
        description="Reología de biotintas — acentos y símbolos: η, γ̇, τ₀",
        owner_id=owner,
        domain_tags=["bioprinting", "rheology"],
        budget=Budget(max_llm_calls=5, max_iterations=4, max_seconds=90.0, max_cost_usd=1.5),
        provenance=Provenance(source="test", created_by=owner, method="unit"),
        **extra,  # type: ignore[arg-type]
    )


def test_project_round_trips_without_loss(clean_db: str) -> None:
    engine = make_engine(clean_db)
    repository = SqlRepository(engine)
    original = _project(member_ids=["zoe", "carol", "adam"])
    repository.add_project(original)
    loaded = repository.get_project(original.id)
    engine.dispose()
    assert loaded == original  # every field, including timestamps, unicode and member order
    assert loaded is not None and loaded.member_ids == ["zoe", "carol", "adam"]


def test_data_survives_a_restart(clean_db: str, tmp_path: Path) -> None:
    """Two independent application instances with separate connection pools."""
    with TestClient(create_app(make_settings(tmp_path / "a", clean_db))) as first:
        assert first.get("/health").json()["storage"] == "postgresql"
        created = first.post("/api/v1/projects", headers=BOB, json={"name": "persistent"})
        project_id = created.json()["id"]

    with TestClient(create_app(make_settings(tmp_path / "b", clean_db))) as second:
        reloaded = second.get(f"/api/v1/projects/{project_id}", headers=BOB)
        assert reloaded.status_code == 200
        assert reloaded.json() == created.json()
        assert second.get(f"/api/v1/projects/{project_id}", headers=CAROL).status_code == 404


def test_listing_is_filtered_in_sql_by_owner_or_membership(clean_db: str) -> None:
    engine = make_engine(clean_db)
    repository = SqlRepository(engine)
    owned = repository.add_project(_project("bob"))
    shared = repository.add_project(_project("alice", member_ids=["bob"]))
    repository.add_project(_project("carol"))  # must never be visible to bob
    visible = {p.id for p in repository.list_projects_for("bob")}
    nobody = repository.list_projects_for("mallory")
    engine.dispose()
    assert visible == {owned.id, shared.id}
    assert nobody == []


def test_duplicate_and_missing_projects(clean_db: str) -> None:
    engine = make_engine(clean_db)
    repository = SqlRepository(engine)
    project = repository.add_project(_project())
    with pytest.raises(ValueError, match="already exists"):
        repository.add_project(project)
    assert repository.get_project("0" * 32) is None
    assert len(repository.list_projects_for("bob")) == 1  # failed insert left nothing behind
    engine.dispose()


def test_orm_models_match_the_migrations(pg_url: str) -> None:
    """Guards against editing orm.py without writing a migration (or the reverse)."""
    engine = make_engine(pg_url)
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()
    assert differences == []


def test_migrations_downgrade_and_upgrade_cleanly(pg_url: str) -> None:
    engine = make_engine(pg_url)
    try:
        downgrade(pg_url, "base")
        assert schema_revisions(engine)[0] is None
        assert "projects" not in inspect(engine).get_table_names()
    finally:
        upgrade(pg_url)
    current, head = schema_revisions(engine)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert current == head == "0009"
    assert {"projects", "project_members", "documents", "project_documents",
            "document_identifiers", "document_fragments", "literature_tasks", "datasets",
            "predictions", "experimental_results", "model_updates",
            "model_activations", "interval_calibrations"} <= tables


def test_app_refuses_to_start_on_an_unmigrated_database(pg_url: str, tmp_path: Path) -> None:
    try:
        downgrade(pg_url, "base")
        with pytest.raises(SchemaOutOfDateError, match="alembic upgrade head"):
            create_app(make_settings(tmp_path, pg_url))
    finally:
        upgrade(pg_url)
