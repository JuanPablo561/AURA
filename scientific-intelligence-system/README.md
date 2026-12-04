# Scientific Intelligence System (SIS)

Research-intelligence platform for biomedicine and biotechnology, with a priority
specialisation in **advanced bioprinting, biofabrication, biomaterials and tissue
engineering**. Built as a modular monolith that can be split later.

SIS has an authenticated FastAPI backend and a Next.js workspace for managing research
projects, collecting literature, searching imported text and fitting steady-shear models.
PostgreSQL is optional for local use and required for data to survive a restart.
`GET /api/v1/system/capabilities` lists the implemented features and their limits.
See [docs/DEVELOPMENT_STATE.md](docs/DEVELOPMENT_STATE.md) for verification and
[ROADMAP.md](ROADMAP.md) for planned work.

## What actually works today

| Capability | Status |
|---|---|
| 22 typed, versioned contracts (schema v1.0) + JSON Schema export | implemented |
| REST API v1 with OpenAPI, API-key auth, project isolation | implemented |
| Literature connectors: Crossref (DOI), PubMed (PMID), Europe PMC (PMID/PMCID/DOI) — lookup, search, preprint/retraction detection | implemented |
| Reference verification by DOI (Crossref, then DataCite) or PMID (PubMed), with recorded retraction or withdrawal and optional title match | implemented for those sources |
| Open-access full-text ingestion (Europe PMC, Creative Commons only) into located paragraph fragments | implemented |
| Lexical search over a project's ingested full text (measured on a smoke set only) | partial |
| Web workspace for projects, literature, rheology, prediction, experiment history and heat diffusion | implemented for these workflows |
| Literature flow: search three sources, choose works, ingest eligible open-access text and return located search matches | implemented |
| Background literature tasks: progress, cancellation and persisted status with PostgreSQL | implemented |
| Project creation, renaming and deletion, with PostgreSQL persistence and project isolation | implemented |
| Project libraries: save a work by DOI, PMID or PMCID (record taken from the source), list, remove; one work stored once across sources; metadata only | implemented |
| Rule-based biosafety + prompt-injection screening (independent of any LLM) | partial |
| Hash-chained append-only audit log with verification endpoint | implemented |
| Unit conversion + dimensional consistency checks (Pint) | implemented |
| Rheology: Newtonian, power law, Bingham, Herschel–Bulkley, Cross, Carreau–Yasuda, with AICc comparison and parameter standard errors | partial |
| Bioprinting physics: analytical power-law pipe flow, Reynolds (Metzner–Reed), Péclet | partial |
| Deterministic intent/domain router | partial |
| Agent registry (6 declared agents) | declarations only — none executable |
| Regression with uncertainty: mean baseline, linear, quadratic, Gaussian process; held-out evaluation, prediction intervals, extrapolation labels (synthetic-data verification only) | partial |
| Experiment registry: stored datasets, predictions frozen before observation, observed results, predicted-vs-observed assessment | partial |
| Monitoring of the active model version: suspected drift over time, interval factor the owner can apply to new predictions | partial — error rates measured on synthetic series only |
| Controlled model update: candidate data version from new observations, comparison with the current one, owner approval with a reason, numbered versions, rollback | partial — nothing is learned automatically; verdict checked on synthetic data only |
| 1D heat diffusion in an insulated slab, with temperature profiles and energy conservation | verified against an analytical solution, experimental validation pending |
| Cognitive engine and general solver integration | interfaces or contracts only |

## Requirements

- Python 3.12+
- PostgreSQL 17 for persistence (optional: without `SIS_DATABASE_URL` storage is in-memory
  and volatile). See [docs/operations/POSTGRES.md](docs/operations/POSTGRES.md)
- Node 24 for the web interface. The backend can also run on its own.

## Install and run locally

Start in `scientific-intelligence-system/` in the AURA checkout.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

In PowerShell, activate with `.\.venv\Scripts\Activate.ps1`. The other Python
commands are the same.

Copy `.env.example` to `.env` in that directory. Set `SIS_API_KEYS` to at
least one entry in the form `key:user_id:role`. Generate a key locally.

```sh
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

To keep projects, library records and task status across restarts, set
`SIS_DATABASE_URL` in `.env` and apply the migrations before starting the API.
Leave the variable empty to use in-memory storage.

```sh
python -m alembic upgrade head
```

Start the API from `scientific-intelligence-system/`.

```sh
python -m uvicorn sis.api.app:create_app --factory --app-dir backend
```

The interactive API reference opens at `http://127.0.0.1:8000/docs`. Protected
routes return HTTP 503 until an operator configures an API key.

## Web interface

With the API running, start the web interface from a second terminal.

```sh
cd frontend
npm ci
npm run dev
```

Open `http://localhost:3000` and enter the key portion of a `SIS_API_KEYS` entry.
The tab holds the key in session storage and sends it as a header through the `/sis`
proxy. Set `SIS_API_URL` in the frontend process environment if your API uses a
different address. With a production build, set it before running `npm run build`.

Use **Projects** to open the library, find and choose works, cancel a background
collection or search imported text. **Rheology** includes a labelled synthetic fitting
example. **Simulation** compares the initial temperature profile with any computed time
in the insulated-slab example. **What works** shows the server's capability list.
The API-key access is intended for local development.

An interrupted PostgreSQL task retains its last recorded progress and any library
records already saved. SIS reports the interruption when the task is next checked.
Start a new collection to retry. Cancellation stops work at a safe checkpoint and
keeps existing library records.

## Tests and checks

```sh
python -m pytest
python -m ruff check .
python -m mypy
```

Set `SIS_TEST_DATABASE_URL` to a dedicated PostgreSQL database whose name ends
in `_test` to run the PostgreSQL cases. The default suite replays provider
responses. Use `python -m pytest -m live` to call live services.

From `frontend/`, with the Python environment active, run the frontend checks.
Playwright starts its own local API and Next.js server using test settings.

```sh
npm test
npm run typecheck
npm run build
npx playwright install chromium
npm run test:e2e
```

To use an installed Chromium, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to its path (the
full `chrome.exe`, for example under `%LOCALAPPDATA%\ms-playwright\chromium-*`). The
API is started with `python`, so the project's virtual environment must be first on
`PATH`. Tests run one at a time because they share one in-memory API process.

## Verify references

Send up to 25 citations to `POST /api/v1/references/verify`, with one `doi` or
`pmid` per citation and an optional `title`. Each result identifies the source and
distinguishes an absent record from a temporary source failure. For a DOI, a Crossref
miss triggers DataCite verification. For a PMID, the endpoint checks PubMed.
The bibliographic match covers the identifier and optional title. A retraction or
withdrawal can only be reported when the source records it.

## Example: fit constitutive models to a flow curve

```sh
curl -X POST http://127.0.0.1:8000/api/v1/rheology/fit \
  -H "X-API-Key: YOUR_API_KEY" -H "Content-Type: application/json" \
  -d "@examples/flow_curve.json"
```

The response reports every candidate model, its parameters with linearised standard
errors, ΔAICc, which models are statistically indistinguishable, and the validity
conditions of each one. It never claims a model is physically correct.

## Example: evaluate regression models and predict with uncertainty

```sh
curl -X POST http://127.0.0.1:8000/api/v1/predictive/regression \
  -H "X-API-Key: YOUR_API_KEY" -H "Content-Type: application/json" \
  -d "@examples/regression.json"
```

The engine holds out test rows, cross-validates a mean baseline, linear, quadratic and
Gaussian-process model on the rest, keeps the simplest one that is not clearly worse,
and reports its error on the held-out rows next to the baseline. Each requested point
comes back with a prediction interval, separate noise and mean uncertainty and a label
saying whether it lies inside the data. Fewer than ten rows, or a variable that never
changes, is refused. The example table is synthetic and labelled as such. What has and
has not been verified: [docs/evaluation/PREDICTIVE_VALIDATION.md](docs/evaluation/PREDICTIVE_VALIDATION.md).

Run `python scripts/run_synthetic_hydrogel.py` for a labelled synthetic case with a
grouped split, frozen predictions and later simulated observations.
[Synthetic hydrogel report](docs/evaluation/SYNTHETIC_HYDROGEL.md)

## Heat diffusion simulation

Open **Simulation** in the workspace or call `POST /api/v1/simulations/heat-diffusion`.
Supply the slab length, thermal diffusivity, duration and one initial temperature
per evenly spaced cell. The response includes snapshots in kelvin, their times,
cell positions, the relative energy error and the numerical method.
[Example request and analytical verification](docs/evaluation/HEAT_DIFFUSION.md)

## Scientific honesty rules this codebase enforces

- Deterministic maths is never delegated to a language model.
- Every document needs a DOI/PMID/PMCID; every evidence fragment keeps source, location
  and retrieval date.
- A claim marked as an evidence-backed fact cannot be created without evidence.
- Synthetic datasets must be labelled synthetic, in the data and in its provenance.
- Uncertainty must name a reproducible method; there are no LLM-generated confidence
  percentages.
- Quantitative predictions must name their model and version, and can be frozen with a
  content hash before any observation arrives.
- Capabilities not yet built are reported as `planned` or `interface_only`, never hidden.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — subsystems, data flow, contracts
- [ROADMAP.md](ROADMAP.md) — phases 0–7 with acceptance criteria
- [TASKS.md](TASKS.md) — done / next / backlog
- [SECURITY.md](SECURITY.md) and [docs/security/SAFETY_POLICY.md](docs/security/SAFETY_POLICY.md)
- [CLAUDE.md](CLAUDE.md) — conventions for continuing this work in a new session
- [docs/adr/](docs/adr/) — architecture decision records

## Scope limits

SIS supports human researchers; it does not replace scientific, clinical, ethical or
institutional review. It does not run physical experiments. Requests aimed at increasing
the hazard of biological agents are refused by an independent control, and dual-use
requests are routed to human review.
