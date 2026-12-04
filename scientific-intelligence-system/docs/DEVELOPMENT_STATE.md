# Development state

## Current increment · 2026-12-04

GitHub `main` had an empty tree at `13bf92f`. The `kenIA.zip` snapshot became the
baseline in the review branch, under `scientific-intelligence-system/`. Its tracked
text files use LF line endings. The history before this branch remains available.

| Area | Current scope |
|---|---|
| API, schema and persistence | FastAPI with API-key access and project isolation. In-memory mode and PostgreSQL 17 through migration `0009`. The 22 primary JSON schemas regenerate unchanged. |
| Literature and evidence | Crossref, PubMed and Europe PMC collection, open-access ingestion and sparse retrieval. New DataCite fallback verifies DOI metadata. Claim–evidence matching, dense retrieval and RAG remain open. |
| Experiments and learning | Frozen predictions, observations, model-version proposals and approvals and interval monitoring. Dataset metadata, updates and histories page in both repositories. The owner sees retained-data errors and the approval restriction. Aggregate assessment and monitoring still read the relevant observations. |
| Predictive evaluation | Grouped or time-ordered splits, uncertainty and extrapolation. The new inert-hydrogel example verifies a complete run with synthetic data. Real measurements and grouped time-aware calibration remain open. |
| Simulation | A typed API and web form for 1D insulated heat diffusion, checked against an analytical solution, grid refinement and energy conservation. Experimental validation and external solvers remain open. |
| Assistant and governance | LLM provider, executable scientific agents, hypothesis generation and digital twins remain open. API keys, rule-based safety checks and a local audit chain provide development-grade controls. Production identity, rate limiting, isolation for tools and independent safety evaluation remain open. |

The initial Linux run used Python 3.12, Node 24 and an isolated PostgreSQL 17 test
database. It found one Gaussian-process gradient test failure among 451 backend
checks. The forward-difference estimate was sensitive to cancellation. A central
difference now checks the unchanged analytical gradient to a stricter tolerance.
The supplied snapshot passed 43 frontend tests, TypeScript, the production build
and 8 Chromium tests before the new increments.

The updated backend passed **486 offline tests** against memory and PostgreSQL and
**5 live connector tests** against Crossref, DataCite, PubMed and Europe PMC. Ruff
and strict mypy passed. The Starlette test client emits an `httpx` deprecation
warning. The warning comes from the existing test integration.

The updated frontend passed **49 Vitest checks** and **10 Chromium scenarios**
against the live local API, plus TypeScript and the production build. Chromium
covered paging datasets and looking up a prediction's dataset outside the current
page, as well as the heat diffusion request and input validation.

## Resume development

1. Read [TASKS.md](../TASKS.md) and [ROADMAP.md](../ROADMAP.md) for pending work.
2. Use [README.md](../README.md) to set up Python and Node. Configure
   `SIS_TEST_DATABASE_URL` with a dedicated `*_test` database to run both stores.
   The test fixtures migrate and truncate that database.
3. Review the [synthetic case](evaluation/SYNTHETIC_HYDROGEL.md) and the
   [thermal solver verification](evaluation/HEAT_DIFFUSION.md) before extending
   either model. Keep computational checks distinct from experimental validation.
4. The next independent scientific tasks are grouped time-order evaluation (**3.4c**)
   or a larger labelled retrieval set (**1.6c / 1.10**). Grounded synthesis still
   requires a configured, authorised LLM provider. Dense retrieval needs a suitable
   embedding model and vector storage.

## Historical snapshots

The following sections preserve the results and machine configuration shipped in the
ZIP. Their outstanding items describe that earlier snapshot.

**Date:** 2026-12-03 · **Phase 0**, **1.1 (persistence)**, **1.3–1.5 (connectors, project libraries, open-access ingestion)** **1.6a (sparse retrieval)**, **1.8a (deterministic literature flow)** and **1.9a (web interface)** and **1.8b/1.9b (choosing works, background collection, project deletion)** complete ·
**Phase 3 first increment (predictive engine)** and **3.2/3.3 (stored datasets, frozen
predictions, observations, assessment)** complete.
**Current increment:** experiment registry over the API (migration 0007).

## Original restart notes

1. The work tree has **no Git history** (Git is not installed). Recovery point: the
   original archive the project was delivered in; everything since is listed in
   `CHANGELOG.md` under "Predictive engine, first increment".
2. Interpreter: `C:\Users\YOUR_USER\.venvs\sis\Scripts\python.exe`. Its editable install
   may point at an older copy of the project; tests are unaffected (`pythonpath=backend`),
   but run `python -m pip install -e ".[dev]"` from this folder before using `uvicorn`
   without `--app-dir backend`.
3. There is no `.env` in this copy. For the PostgreSQL half of the suite set
   `SIS_TEST_DATABASE_URL` (see operations/POSTGRES.md); without it those tests are
   skipped visibly.
4. Baseline to reproduce before changing anything: the "Current checks" table below.
5. Next task: **3.5** in `TASKS.md` (end-to-end hydrogel case on a labelled synthetic
   dataset), or 3.4c / 5.4. 3.4, 3.4b and 5.1 to 5.3 are done. Phase 2 work stays
   blocked on an LLM key.
5b. Chromium tests: from `frontend/`, put the virtual environment first on `PATH`, set
   `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to the installed `chromium-1243\chrome-win64\chrome.exe`
   (the package wants a newer headless build that is not downloaded) and run
   `npx playwright test`.
6. The development database `sis` is still at migration 0006 (head is now 0009): run
   `python -m alembic upgrade head` before starting the API against it. Only
   `sis_test` was migrated (by the test suite).

## Snapshot checks (2026-12-04, Windows 11, Python 3.15.0, Node 26.14, PostgreSQL 17.6)

| Check | Result |
|---|---|
| Backend suite with in-memory and PostgreSQL cases | 451 passed, 4 live deselected |
| Ruff and strict mypy (68 source files) | Passed |
| Contract export | 22 schemas exported; `ExperimentalDataset` gained three optional fields, the rest unchanged |
| Frontend unit and component tests | 43 passed |
| TypeScript and Next.js production build | Passed |
| Live API process + Prediction screen in a browser (synthetic example) | Passed |
| Live API (in-memory), no browser: apply interval factor 3.762, new prediction's half-width 0.3315 -> 1.2470 (same centre), withdraw restores 0.3315 (synthetic example) | Passed |
| Live API (in-memory) + "Model data version" in a browser: evaluate, approve as version 2, switch back to version 1 (synthetic example) | Passed |
| Live API (in-memory) + "Datasets and predictions" tab in a browser: predict and store, record a measurement, assessment (synthetic example) | Passed |
| Predictive simulation study (`scripts/evaluate_predictive.py`) | see evaluation/PREDICTIVE_VALIDATION.md |
| Split study (`scripts/evaluate_splits.py 60`, synthetic) | see evaluation/SPLIT_VALIDATION.md |
| Live connector checks (`pytest -m live`) | not re-run in this increment |
| Playwright on Chromium 1243 (installed build, real API in memory, synthetic data) | 8 passed: 3 workspace/rheology, 4 datasets / model versions / monitoring, 1 Prediction screen. No test of the literature screens |

## Checks of the previous increment (Linux, Python 3.12, Node 24, PostgreSQL 17)

| Check | Result |
|---|---|
| Backend suite with in-memory and PostgreSQL cases | 330 passed |
| Live connector checks | 4 passed |
| Ruff and strict mypy | Passed |
| Contract export | All 22 schemas match after normalizing line endings |
| Frontend unit and component tests | 28 passed |
| TypeScript and Next.js production build | Passed |
| Playwright on Chromium | 3 passed |

## Original Windows development environment

| Item | Value |
|---|---|
| OS | Windows 11 Home Single Language 10.0.26300 (session has **no administrator rights**) |
| Python | 3.15.0 (`C:\Python315`), 3.11 also present |
| Virtual environment | `C:\Users\YOUR_USER\.venvs\sis` (outside the project: see blocker history) |
| PostgreSQL | 17.6 portable, `C:\Users\YOUR_USER\postgres`, `127.0.0.1:5433`, databases `sis` and `sis_test` — see [operations/POSTGRES.md](operations/POSTGRES.md) |
| Node / npm | 24.22.0 / 11.19.1 |
| Git, Docker | **not installed** |
| Hardware | i7-1255U, 12 logical cores, 15.7 GB RAM, ~14 GB free disk |
| Key packages | fastapi 0.165, pydantic 2.14.4, SQLAlchemy 2.1.9, alembic 1.20.1, psycopg 3.3.9 (binary), numpy 2.5.5, scipy 1.18.1, Pint 0.26.2, pytest 9.2, ruff 0.17.6, mypy 2.4.1 |

## Original Windows checks

```
pytest                 -> 309 passed, 4 deselected (27.4 s)
                          (API suite runs twice: in-memory and real PostgreSQL;
                           Crossref answers are replayed recordings of the real API)
pytest -m live         -> 4 passed (real calls to Crossref, NCBI E-utilities, Europe PMC;
                          41 s on the last run)
live HTTP smoke        -> real server + real Crossref: found / found_title_mismatch /
                          found_retracted / not_found / invalid_identifier all correct
ruff check .           -> All checks passed!
mypy (strict)          -> Success: no issues found in 56 source files
alembic current        -> 0005 (head) on database `sis`
retrieval smoke set    -> PostgreSQL P@3 0.40, R@5 0.63, MRR 0.90; in-memory P@3 0.33,
                          R@5 0.63, MRR 0.75; abstention 1/1 on both (6 queries, 18
                          fragments: not a benchmark; see evaluation/RETRIEVAL_BASELINE.md)
frontend               -> vitest 26 passed (5 of them component tests in jsdom); tsc
                          --noEmit clean; next build succeeded
browser check 2 (manual)-> candidates listed from the three real sources, two chosen,
                          background collection showed its progress and finished with
                          "2 saved"; the throwaway project was then deleted from the page
browser check (manual) -> real backend (PostgreSQL) + real sources through the interface:
                          wrong key rejected, key accepted, project created, work added
                          by PMCID, invalid identifier explained, stored text read,
                          literature flow completed after more than 40 s through the
                          proxy, search returned located passages, a blocked query showed
                          the safety message, no horizontal overflow at 375 px
live flow smoke        -> real PostgreSQL + the three real sources, question "gelatin
                          methacryloyl bioink rheology printability": 8 candidates, 5 works
                          saved (one found by both Crossref and PubMed and stored once),
                          3 with open-access text, 2 refused by the gate, 8 fragments
                          returned from 2 documents; first run 70 s, repeat 0.1 s.
                          It also exposed and led to fixing an empty Crossref search
live search smoke      -> real PostgreSQL, the 59 fragments ingested earlier: a query on
                          extrusion/nozzle/shear ranked the extrusion subsection first;
                          an off-topic query returned nothing with the explanatory message
live ingestion smoke   -> real PostgreSQL + real Europe PMC: PMC13802926 (CC BY) ingested
                          into 59 fragments (5 captions, 0 flagged); re-ingestion kept 59;
                          a non-open article was refused with 409; a second application
                          instance still listed 59
live cross-source smoke-> real PostgreSQL + real APIs: saved by DOI from Crossref (201), then
                          by PMID from PubMed (200, same id, PMID added, version 2, title
                          kept); PubMed retracted record flagged; unknown PMID 404; Europe
                          PMC lookup by PMID and a PubMed search answered
live library smoke     -> real PostgreSQL + real Crossref: save 201, save again 200 with the
                          same id and version 1, unknown DOI 404, still listed by a second
                          application instance, remove 204
live restart test      -> project created through API process #1 (storage=postgresql),
                          process killed, API process #2 returned the identical project
```

## Resolved since Phase 0

- **mypy could not run** (compiled extension failed to load: path too long). Fixed by
  moving the virtual environment to a short path. Types are now machine-verified.
- **No persistence.** Projects now persist in PostgreSQL.

## Blockers and limitations recorded in the snapshot

1. **Git is not installed**: no version control or history yet.
2. **PostgreSQL does not auto-start** after a reboot or logoff. Start it with the command
   in operations/POSTGRES.md. Registering a logon task was deliberately left to the user.
3. **Projects, library records and full-text fragments are persisted.** Full text exists
   only for open-access articles someone has ingested. Library records are not re-checked
   automatically: a retraction published later is seen only when the work is saved again.
   Evidence, hypotheses, predictions and the audit log are not in the database yet.
4. **Projects can be created, renamed and deleted.** Project sharing remains pending.
   Deleting a project retains bibliographic records, which can belong to other projects.
4a. **Tasks keep their status in PostgreSQL** and can be cancelled. A restart interrupts
   unfinished work and retains prior library writes. Execution is serial per worker.
   In-memory mode loses tasks at restart.
5. **No LLM.** A web interface exists (`frontend/`) but covers only projects, library,
   search, the literature flow and rheology. It has API client, component and Chromium
   tests. The literature flow returns sources and passages for the researcher to review.
5a. **PubMed records have no abstract** and abbreviated author names (ESummary). Europe
   PMC was intermittently slow / returning 503 during development; with the default 10 s
   timeout such calls surface as 503 "could not be consulted" (never as "not found").
5e. **The literature flow collects sources and retrieved text.** Candidates use the
   sources' own interleaved ranking. Researchers select works before the background
   task starts. The question is sent to the sources verbatim.
5d. **Retrieval is lexical only and barely evaluated.** No synonyms or paraphrases, no
   relevance threshold (weak matches are returned), English stemming only. The only
   measurement is a 6-query smoke set labelled by the developer.
5c. **Ingestion is paragraph-level and partial**: no table cells, formulae, figures,
   supplementary files or references; only Europe PMC's open-access subset.
5b. **Reference verification supports Crossref DOIs and PubMed PMIDs.** It checks
   existence, recorded retraction and optional title match. Claim validation remains
   pending. Retraction detection depends on the index receiving the notice.
6. **Agents are declarations** (`interface_only`); none can execute.
7. **Safety screening is lexical**, English and Spanish, with **unmeasured** error rates.
   It does not replace institutional biosafety review.
8. **Intent router accuracy is unmeasured** (keyword baseline).
9. **No sandboxing, rate limiting or OIDC.** API-key auth is development-grade.
10. **pgvector is not installed** — needed for retrieval (Phase 1.6); on Windows it must be
    built or obtained as a binary for this PostgreSQL.
11. **Rheology engine**: no viscoelastic models; uncertainty is linearised parameter
    uncertainty, not predictive intervals.
11a. **Predictive engine**: verified on synthetic data and closed-form results only, never
    on experimental data. Fitted models are not stored (recomputed from dataset + seed).
    Grouped and time-ordered splits (3.4, 3.4b) cover the stateless regression route,
    stored datasets and model updates. For a stored dataset an approved observation row
    is treated as a group of its own and as later than every table row, whatever batch
    or date it really had. The relation is fixed when the dataset is stored. The
    held-out comparison of a model update still scores observations by random folds.
    The splits change how a model is tested and chosen, not its
    intervals: on synthetic batches 95 % intervals covered 0.93 of new-batch rows with
    the grouped split, and about 0.35 of the next period under drift with either split
    (`docs/evaluation/SPLIT_VALIDATION.md`). The time-ordered estimate was still
    optimistic under drift (0.80 of the real error). Group labels and time values are
    part of a stored dataset's hash but not of the hash the stateless route reports.
    Groups and time order cannot be combined. Intervals ignore
    model-choice and GP hyperparameter uncertainty: observed coverage was 0.93–0.94 for a
    nominal 0.95 in simulation. Exact GP limited to 400 rows. Continuous inputs only.
11b. **Experiment registry**: predictions and the observations of one prediction are
    paged; datasets, model updates and histories are not, and the assessment and
    monitoring routes still read every prediction of the project. The observation page
    is cut after loading all of that prediction's results. It scores stored
    predictions against observations; it does not update any model. Whether an
    observation is genuine is vouched for by the user who records it (`authorized_by`)
    and cannot be checked by the system.
11c. **Controlled model update** (5.1): the retained-data guard also refuses a candidate
    that is far better on the new points when the old rows carry a smooth structure the
    current model captures and the refit loses (found while writing the browser tests;
    recorded in `test_model_updates_api.py`). With random noise it refused 0 of 24
    improving candidates in an ad-hoc check. The owner cannot override it.
    The web section shows the decision controls to every
    member and relies on the API to refuse non-owners. A "model version" is a data version;
    no fitted model is stored. The verdict rests on at least 5 new observations, a
    Wilcoxon test with little power at that size, and a judgement-chosen guard (the
    candidate may not fit the retained rows more than 2x worse); see
    `docs/evaluation/MODEL_UPDATE_VALIDATION.md` for measured behaviour on synthetic
    data. Observations taken at points chosen after seeing the model are not a random
    sample, so the comparison describes those points only. Proposer and approver may
    be the same person (the owner). No drift detection.
11d. **Monitoring** (5.2): advisory and read-only. Drift detection is weak with few
    observations (about 20 % of real drifts flagged at n = 12, see
    `docs/evaluation/MONITORING_VALIDATION.md`); small bias shifts go unnoticed. The
    interval factor assumes exchangeable errors; applying it (5.2b) is the owner's
    decision, is not itself validated by a held-out comparison, and has no upper bound
    (a very large factor means the model is wrong, not that wide intervals fix it).
    Time order is the user-supplied `observed_at`. The Chromium test covers one
    scenario (24 observations, no drift, factor above 1); the drift warning and a
    factor below 1 are covered by component tests only.
12. **Nozzle physics** is an idealised analytical model, verified against its exact
    solution and a mass-conservation integral, **not** against experiments.
13. **CI workflow has never run** (no Git remote). It is written, not proven.

## Decisions taken without asking (assumptions)

See `docs/adr/`. Since Phase 0: PostgreSQL 17.6 rather than 18 (extension compatibility);
portable per-user install on port 5433 rather than a system service; documents/evidence
tables deferred until a connector fills them; the application refuses to start on an
unmigrated database instead of migrating itself (ADR-0006).

## Next increment proposed in the snapshot

Not blocked: **3.5** end-to-end hydrogel case on a labelled synthetic dataset (it
exercises everything built so far in one documented run), then 3.4c or 5.4.

Blocked on the user:

**A. LLM provider (1.2)** — needs an API key supplied through the environment. Unlocks
grounded synthesis over the fragments the literature flow returns, with citations
checked against the stored fragments.

**B. Dense retrieval and hybrid fusion (1.6b)** — needs pgvector installed on this
PostgreSQL (a compiled extension; on Windows it must be built or obtained as a binary)
and an embedding provider (a local model, which is a large download, or a paid API).

Other open Phase 1 work includes DataCite reference verification, resumable task
execution and a larger, expert-reviewed retrieval evaluation.

Test data left in the real database `sis` by live smoke runs: projects `smoke-library`,
`smoke-sources`, `smoke-ingest`, two named `smoke-flow` and `GelMA bioinks` (browser check,
owned by the throwaway user `local-dev`). They can now be deleted from the interface or with `DELETE /projects/{id}` by their owner.

Optional: `SIS_CONNECTOR_CONTACT_EMAIL` if you want Crossref's polite pool. It is not
set, so no address is being sent.
