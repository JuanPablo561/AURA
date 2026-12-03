# Local PostgreSQL (development)

## What is installed on this machine

| Item | Value |
|---|---|
| Version | PostgreSQL 17.6 (x86_64-windows, msvc) — official EDB binaries zip |
| Source | `https://get.enterprisedb.com/postgresql/postgresql-17.6-1-windows-x64-binaries.zip` (314.6 MB) |
| SHA-256 of the download | `D378882ABD001A186735ACD6F6BA716BCA6CCD192E800412D4FD15ED25376B3E` (computed locally; EDB publishes no checksum file for this zip) |
| Binaries | `C:\Users\YOUR_USER\postgres\pgsql\` |
| Data directory | `C:\Users\YOUR_USER\postgres\data\` |
| Server log | `C:\Users\YOUR_USER\postgres\log\server.log` |
| Listens on | `127.0.0.1:5433` only (not reachable from the network) |
| Authentication | `scram-sha-256` over TCP |
| Superuser | `postgres` — password in `C:\Users\YOUR_USER\postgres\.superpass` (readable by your Windows user only) |
| Application role | `sis` — no superuser, no createdb, no createrole |
| Databases | `sis` (application), `sis_test` (test suite; truncated by tests) |
| App credentials | in the project's `.env` (git-ignored): `SIS_DATABASE_URL`, `SIS_TEST_DATABASE_URL` |

It is a **portable, per-user install**: no administrator rights were used, no Windows
service was registered, nothing was written to `Program Files` or the registry.

Why 17.6 and not 18: maximum compatibility with extensions — `pgvector`, needed for
retrieval in Phase 1, is long-established on 17.

## Start and stop

The server does **not** start automatically after a reboot or logoff.

```powershell
Start-Process C:\Users\YOUR_USER\postgres\pg-start.cmd -WindowStyle Hidden
```

```powershell
C:\Users\YOUR_USER\postgres\pg-stop.cmd
```

```powershell
C:\Users\YOUR_USER\postgres\pgsql\bin\pg_ctl.exe -D C:\Users\YOUR_USER\postgres\data status
```

Start it with `Start-Process` as shown (its own hidden console). Starting `pg_ctl` directly
inside a terminal that is later closed takes the server down with it.

### Optional: start automatically at logon

Not configured — that is persistent system configuration, so it is your decision. To
enable it yourself:

```powershell
schtasks /create /tn "SIS PostgreSQL 17" /tr "C:\Users\YOUR_USER\postgres\pg-start.cmd" /sc onlogon /rl limited
```

## Migrations

The application never creates or alters tables. It checks at startup that the database is
at the latest migration and refuses to start otherwise.

```powershell
python -m alembic upgrade head
```

```powershell
python -m alembic current
```

```powershell
python -m alembic revision -m "describe the change"
```

Migrations are written by hand in `backend/sis/migrations/versions/`. A test
(`test_orm_models_match_the_migrations`) fails if `repositories/orm.py` and the migrations
disagree.

Migration `0006` adds project-scoped literature task snapshots. Completed reports
and progress survive API restarts. On the next status request, a task whose worker
session disappeared is marked interrupted. Works already committed remain in the
library. Downgrading past `0006` drops the task history.

## Uninstall completely

```powershell
C:\Users\YOUR_USER\postgres\pg-stop.cmd
```

```powershell
Remove-Item -Recurse -Force C:\Users\YOUR_USER\postgres
```

This deletes the binaries **and all data**. Nothing else on the system refers to it.

## Not done yet

- `pgvector` extension (Phase 1 retrieval): on Windows it must be built against this
  PostgreSQL or obtained as a prebuilt binary; to be decided when retrieval starts.
- Backups (`pg_dump`) and TLS — unnecessary for a localhost-only development database,
  required before any shared or production deployment.
