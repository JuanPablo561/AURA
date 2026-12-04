"""Runtime configuration. Secrets come from the environment, never from the repository."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIS_", env_file=".env", extra="ignore")

    environment: str = "development"
    # Comma-separated "key:user_id:role" entries. Roles: admin, researcher.
    # Empty means authentication is NOT configured and protected endpoints fail closed.
    api_keys: str = ""
    # SQLAlchemy URL, e.g. postgresql+psycopg://user:password@127.0.0.1:5433/sis
    # Empty means the volatile in-memory repository is used (reported by /health).
    database_url: str = ""
    # Used only by the test suite; its database name must end in "_test".
    test_database_url: str = ""
    crossref_base_url: str = "https://api.crossref.org"
    datacite_base_url: str = "https://api.datacite.org"
    europepmc_base_url: str = "https://www.ebi.ac.uk/europepmc/webservices/rest"
    pubmed_base_url: str = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    # NCBI allows 3 requests/second without an API key; stay below it.
    ncbi_min_interval_seconds: float = 0.34
    # Optional contact address for the literature sources (Crossref "polite pool", NCBI
    # "email" parameter). Sent ONLY if set; empty by default so no personal data leaves.
    connector_contact_email: str = ""
    connector_timeout_seconds: float = 10.0
    connector_min_interval_seconds: float = 0.25
    audit_log_path: Path = Path("var/audit/audit.jsonl")
    max_text_chars: int = 20_000
    max_data_points: int = 10_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
