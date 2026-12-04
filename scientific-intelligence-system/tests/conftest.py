"""Shared fixtures. The API keys below are test-only values, valid nowhere else.

Every test that uses ``client`` or ``settings`` runs twice: against the in-memory
repository and against a real PostgreSQL test database (no mocks). The PostgreSQL runs
are skipped, visibly, only when SIS_TEST_DATABASE_URL is not configured; if it is
configured but unreachable they fail.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import make_url, text

from sis.api.app import create_app
from sis.core.config import Settings
from sis.repositories.database import make_engine, upgrade
from tests.literature_replay import replay_transport

ADMIN = {"X-API-Key": "test-admin-key-000001"}
BOB = {"X-API-Key": "test-researcher-key-bob"}
CAROL = {"X-API-Key": "test-researcher-key-carol"}
TEST_KEYS = (
    "test-admin-key-000001:alice:admin,"
    "test-researcher-key-bob:bob:researcher,"
    "test-researcher-key-carol:carol:researcher"
)


def make_settings(tmp_path: Path, database_url: str = "", api_keys: str = TEST_KEYS) -> Settings:
    """Settings that ignore the developer's .env, so tests never touch the real database."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        api_keys=api_keys,
        audit_log_path=tmp_path / "audit" / "audit.jsonl",
        database_url=database_url,
        connector_min_interval_seconds=0.0,
        ncbi_min_interval_seconds=0.0,
        connector_contact_email="",
    )


@pytest.fixture(scope="session")
def pg_url() -> str:
    url = os.environ.get("SIS_TEST_DATABASE_URL") or Settings().test_database_url
    if not url:
        pytest.skip("SIS_TEST_DATABASE_URL is not configured: PostgreSQL tests not run")
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        raise RuntimeError(f"refusing to run tests against database '{database}' (needs *_test)")
    upgrade(url)  # an unreachable server raises here: a configured database must work
    return url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    engine = make_engine(pg_url)
    with engine.begin() as connection:
        connection.execute(text(
            "TRUNCATE interval_calibrations, model_activations, model_updates, "
            "experimental_results, predictions, datasets, "
            "document_fragments,project_documents, document_identifiers, documents, "
            "literature_tasks, project_members, projects"
        ))
    engine.dispose()
    return pg_url


@pytest.fixture(params=["memory", "postgresql"])
def settings(request: pytest.FixtureRequest, tmp_path: Path) -> Settings:
    url = request.getfixturevalue("clean_db") if request.param == "postgresql" else ""
    return make_settings(tmp_path, database_url=url)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    # External connectors replay recorded responses; unrecorded requests raise.
    with TestClient(create_app(settings, http_transport=replay_transport())) as test_client:
        yield test_client
