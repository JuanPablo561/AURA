# ADR-0006 — PostgreSQL persistence: portable install, relational columns, explicit migrations

- **Status:** accepted
- **Date:** 2026-12-03

## Context

Phase 1.1 needs durable, project-isolated storage. The machine has no Docker and the
development session has no administrator rights. A long working-folder path also prevented
compiled Python extensions (mypy, the psycopg driver) from loading.

## Decisions

1. **Portable PostgreSQL 17.6** from the official EDB binaries zip, installed per user at
   `C:\Users\YOUR_USER\postgres`, listening on `127.0.0.1:5433`. No service, no admin, fully
   removable. Version 17 over 18 for extension compatibility (pgvector).
2. **Least-privilege application role** `sis` (no superuser/createdb/createrole) owning two
   databases: `sis` and `sis_test`. Tests refuse to run against a database whose name does
   not end in `_test`, and ignore the developer's `.env` for the application database.
3. **Relational columns plus JSONB for nested values.** Queryable fields (`owner_id`,
   timestamps, `archived`) are columns; `budget`, `provenance`, `domain_tags` are JSONB.
   Membership is a separate indexed table so access control is enforced *in the SQL query*:
   rows of other users never leave the database.
4. **Contracts are re-validated on read.** A row that no longer satisfies
   `ResearchProject` raises instead of being passed along.
5. **The application never migrates itself.** It checks the Alembic revision at startup
   and refuses to start on mismatch. Migrations are hand-written and reviewed; a test
   compares ORM metadata against the migrated schema to detect drift.
6. **Every API test runs against both repositories** (in-memory and PostgreSQL) through a
   parametrised fixture, so the port's two implementations cannot diverge silently.
7. **Virtual environment outside the project**, at `C:\Users\YOUR_USER\.venvs\sis`, because
   the session folder's path length broke compiled extensions. In a normally located
   checkout a local `.venv` works.

## Consequences

Data survives restarts (verified with two separate API processes). `mypy --strict` now
runs and passes. The server does not auto-start after reboot — enabling that is left to
the user (see docs/operations/POSTGRES.md). The in-memory repository remains for
zero-setup runs and is reported by `/health` as `"storage": "memory"`.

A defect found by the dual-backend tests: `timestamptz` values came back in the session's
time zone, changing the API's representation after a restart. Fixed by normalising to UTC
on read.

## Deferred

Documents and evidence tables arrive with the first connector that fills them, rather than
as unused schema now. The audit log stays a hash-chained file for the moment.
