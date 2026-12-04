# CLAUDE.md — working agreement for this repository

## Project

Scientific Intelligence System (SIS): a research-intelligence platform for biomedicine and
biotechnology, specialised in advanced bioprinting, biofabrication, biomaterials and
tissue engineering. Users are PhD students, postdocs and research groups. It is not a
chatbot wrapper: language models are one component among deterministic engines.

Read [docs/DEVELOPMENT_STATE.md](docs/DEVELOPMENT_STATE.md) first — it holds the current
state, blockers and the recommended next increment.

## Hard rules

1. **Never fabricate** references, DOIs, data, experimental results, probabilities,
   accuracy figures or benchmark numbers.
2. **Never claim an untested capability.** `backend/sis/engines/capabilities.py` is the
   single source of truth and must be updated in the same change as the code.
3. **Never say a test passed without running it.** Paste real output. Mocks are fine for
   unit tests but are never evidence that an integration works.
4. **Never use an LLM for deterministic work** (arithmetic, unit conversion, fitting,
   statistics, schema validation).
5. **Never weaken `backend/sis/security/`** to make a test or feature pass; and never
   change a test to hide a defect — fix the code or report the defect.
6. **No secrets in the repository.** Configuration comes from `SIS_*` environment
   variables; `.env` is git-ignored.
7. **Physical values carry units.** Convert through `engines/mathematical/units.py` and
   let it reject dimensional inconsistencies.
8. **Report limitations** of every model, fit and simulation in the result contract
   itself, not only in prose.
9. **Synthetic data stays labelled** as synthetic end to end.
10. **Biological capabilities stay under the independent safety control** and human
    supervision. The system never runs physical experiments.

## Conventions

- Python 3.12+, 100-column lines, `ruff` (E,F,I,B,UP,SIM) and strict `mypy`.
- Pydantic v2 models inherit `SISModel` (`extra="forbid"`); entities inherit `Entity`.
- Modules depend on `sis.contracts` and `sis.interfaces`, never on another module's
  internals. Nothing imports `sis.api`.
- Enums are `StrEnum` so they serialise as readable strings.
- Docstrings state scope *and* what is not implemented, with the phase that will add it.
- Tests live in `tests/{unit,integration,scientific,security}`; scientific tests compare
  against analytical solutions or recover known parameters with a fixed seed
  (`SEED = 20261203`).
- New API routes: versioned under `/api/v1`, authenticated, safety-screened when they
  accept free text, and audited.

## Commands

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check .
python -m mypy
python scripts\export_schemas.py
python -m alembic upgrade head
python -m uvicorn sis.api.app:create_app --factory --app-dir backend
```

Frontend (from `frontend/`): `npm install`, `npm test`, `npm run typecheck`,
`npm run build`, `npm run dev`. It needs the API running on `SIS_API_URL` (default
`http://127.0.0.1:8000`).

On this machine the virtual environment lives at `C:\Users\YOUR_USER\.venvs\sis` (short path:
the session folder is too deep for compiled extensions), so the interpreter is
`C:\Users\YOUR_USER\.venvs\sis\Scripts\python.exe`. PostgreSQL must be running for the
PostgreSQL half of the test suite: see [docs/operations/POSTGRES.md](docs/operations/POSTGRES.md).

Persistence rules: schema changes only through hand-written Alembic migrations; the app
never migrates itself; tests run only against a database named `*_test`; every repository
feature must pass against both the in-memory and the SQL implementation.

## Definition of done for any increment

Real implementation · acceptance criteria written down · tests written **and executed**
with output shown · documentation updated (`CHANGELOG.md`, `TASKS.md`,
`docs/DEVELOPMENT_STATE.md`, `capabilities.py`) · errors handled · no exposed secrets ·
limitations documented · results reproducible.

## Phase discipline

Follow [ROADMAP.md](ROADMAP.md). Do not start a later phase while its dependencies are
unimplemented, and do not implement a whole phase in one pass: small, verifiable
increments, each with passing tests.
