"""Alembic environment. The URL comes from the Alembic config when set programmatically
(tests, startup helpers) and otherwise from SIS_DATABASE_URL — never from a committed file."""

from alembic import context
from sqlalchemy import create_engine

from sis.core.config import get_settings
from sis.repositories.orm import Base

target_metadata = Base.metadata


def _url() -> str:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    if not url:
        raise RuntimeError("No database URL: set SIS_DATABASE_URL (see .env.example).")
    return url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
