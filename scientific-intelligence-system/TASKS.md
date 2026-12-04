# Tasks

## Completed (Phase 0, 2026-12-03)

- [x] Inspect environment; record versions, hardware and missing tools
- [x] Define repository structure (`backend/sis` as the single domain package)
- [x] 22 primary contracts with enforced scientific invariants + JSON Schema export script
- [x] 10 abstract interfaces (ports)
- [x] Settings with environment-only secrets
- [x] Fail-closed API-key authentication with roles
- [x] Rule-based biosafety + prompt-injection policy, stage-aware
- [x] Hash-chained audit log with verification
- [x] In-memory project repository with isolation
- [x] Deterministic intent/domain router (minimal pipeline selection)
- [x] Agent registry with 6 declared specs (not executable)
- [x] Unit conversion and dimensional checks (Pint)
- [x] Rheology engine: 6 constitutive models, standard errors, AICc ranking, warnings
- [x] Bioprinting physics: analytical power-law pipe flow, Reynolds, Péclet
- [x] Capability registry (honest status, exposed over the API)
- [x] FastAPI v1 with OpenAPI: projects, agents, safety, intent, rheology, flow, audit
- [x] 100 tests (unit, integration, scientific, security) — all executed and passing
- [x] ruff clean; CI workflow; 5 ADRs; README/ARCHITECTURE/ROADMAP/SECURITY/CLAUDE docs

## Completed (Phase 1.1, 2026-12-03)

- [x] PostgreSQL 17.6 installed (portable, per-user, 127.0.0.1:5433); role `sis`,
      databases `sis` and `sis_test`
- [x] SQLAlchemy models, hand-written Alembic migration `0001`, `SqlRepository` behind the
      existing `MemoryRepository` port; isolation enforced in SQL
- [x] Startup schema check (refuses to run on an unmigrated database)
- [x] Whole API suite parametrised over both repositories; persistence, restart, drift,
      downgrade/upgrade and unmigrated-startup tests — 122 passing
- [x] Virtual environment moved to a short path; `mypy --strict` now runs clean
- [x] ADR-0006, docs/operations/POSTGRES.md, CI PostgreSQL service

## Completed (Phase 1.3 + part of 1.7, 2026-12-03)

- [x] Shared HTTP layer: timeouts, bounded retries with backoff, Retry-After, client-side
      rate limiting, TTL cache; outage (`ConnectorUnavailableError`) kept distinct from
      absence (`None`)
- [x] Crossref connector: DOI normalisation, lookup, bibliographic search, mapping to
      `ScientificDocument` with provenance; preprint and retraction detection
- [x] Reference verification service and `POST /api/v1/references/verify` (existence,
      retraction, optional title match) — Crossref only
- [x] Fixtures recorded from the real API; replay transport that fails on unrecorded
      requests; opt-in `live` test. 170 offline tests + 1 live test passing

## Completed (Phase 1.5a: project libraries, 2026-12-03)

- [x] `documents` / `project_documents` tables (migration 0002) and repository methods on
      both stores; identity by DOI (case-insensitive) → PMID → PMCID
- [x] Library endpoints (save by DOI, list, remove), audited and project-isolated
- [x] Acceptance met: same DOI twice → one document; invisible across projects; survives
      a restart; passes against both repositories. 191 offline tests + 1 live test

## Completed (Phase 1.4: PubMed + Europe PMC, 2026-12-03)

- [x] PubMed connector (ESearch/ESummary) and Europe PMC connector (PMID, PMCID, DOI)
- [x] Cross-source deduplication through any shared identifier (migration 0003) with an
      enrich-not-rewrite merge rule
- [x] Generic `/literature/{source}/...` routes; library accepts DOI, PMID or PMCID
- [x] Recorded fixtures for both sources, resumable recorder, live tests.
      216 offline tests + 3 live tests passing

## Completed (Phase 1.5: open-access full-text ingestion, 2026-12-03)

- [x] JATS paragraph splitter (deterministic, defusedxml) with section path per passage
- [x] Ingestion service with open-access + Creative Commons gate; fragments stored as
      `ScientificEvidence` (migration 0004), screened as retrieved content
- [x] `POST .../fulltext` and `GET .../fragments`; idempotent re-ingestion
- [x] 237 offline tests + 4 live tests passing

## Completed (Phase 1.6a: sparse retrieval, 2026-12-03)

- [x] Project-scoped lexical search on both repositories (migration 0005)
- [x] `GET /projects/{id}/search`; `RetrievalEngine` port implemented
- [x] Labelled smoke set + measured baseline committed; 265 offline tests passing

## Completed (Phase 1.8a: deterministic literature flow, 2026-12-03)

- [x] `POST /projects/{id}/literature-flow`: search 3 sources, round-robin selection with
      cross-source merge, save, gated ingestion, fragments grouped by document
- [x] Outages reported per source and per document; all sources down -> 503, no changes
- [x] Fixed: Crossref search returned nothing when supplementary files filled the top rows
- [x] 293 offline tests + 4 live tests passing

## Completed (Phase 1.9a: web interface, 2026-12-03)

- [x] `frontend/` (Next.js 16, React 19, TypeScript strict): key gate, projects, library,
      search, literature flow, capability list
- [x] Same-origin proxy to the API (no CORS, key only in a header)
- [x] 20 unit tests (client and formatting), type check and production build passing;
      checked by hand in a browser against the real backend and sources

## Completed (Phase 1.8b / 1.9b, 2026-12-03)

- [x] Candidate listing and `selected_keys`; background flow task with progress
- [x] Delete project (API, both repositories, interface)
- [x] Interface: choose works, live progress; component tests in jsdom

## Completed (Phase 1 MVP work, 2026-12-03)

- [x] Verify DOI and PMID citations together through Crossref and PubMed.
- [x] Rename projects through the API and web workspace with owner-only writes.
- [x] Record literature task progress and results in PostgreSQL, report interruptions
      after restart, and allow cooperative cancellation in the API and workspace.
- [x] Compare steady-shear rheology fits from the web workspace using measured or
      labeled synthetic inputs.
- [x] Automated Chromium checks for API-key sign-in, project lifecycle and the
      synthetic rheology example.

## Completed (Phase 3, first increment: predictive engine, 2026-12-03)

Started ahead of the remaining Phase 1 items because those are blocked on user input
and this is not (ADR-0007).

- [x] Regression models behind `PredictiveModelInterface`: mean baseline, linear,
      quadratic, exact Gaussian process (NumPy/SciPy)
- [x] Held-out test set, cross-validated choice with parsimony rule, baseline comparison
- [x] MAE/MSE/RMSE/R², interval coverage, calibration gap; noise vs mean uncertainty
- [x] Extrapolation labels; refusal on insufficient or degenerate data
- [x] `POST /predictive/regression`, web screen, audit with data hash
- [x] 38 backend + 3 frontend tests; simulation study with recorded results

## Next (Phase 3, in order)

- [x] **3.2** Datasets stored per project (content hash, synthetic flag; migration 0007,
      both stores). Fitted models are recomputed from dataset + seed, not stored
- [x] **3.3** Frozen `Prediction` records, `ExperimentalResult` observations with unit
      conversion, predicted-vs-observed assessment with a calibration test (2026-12-03)
- [x] **3.3b** Web screen (project tab "Datasets and predictions"): add/delete datasets,
      predict and store, record measurements, assessment summary (2026-12-03)
- [x] **5.1** Controlled update: refit on dataset + accepted observations as a candidate,
      compare with the current model on held-out observations, human approval, version
      history and rollback (2026-12-03; migration 0008, both stores)
- [x] **5.1b** Web screen for model updates (state, candidate comparison, decision,
      rollback) inside each dataset of the project tab (2026-12-03)
- [x] **5.2** Drift detection over time and an advisory interval factor, for the active
      data version (2026-12-03; `services/monitoring.py`, API and web, read-only)
- [x] **5.2b** Owner applies / withdraws the interval factor for new predictions of a
      data version (2026-12-04; migration 0009, both stores, API and web)
- [x] **5.3** Chromium tests for the dataset, model-update and monitoring screens;
      pagination of predictions and observations (2026-12-04; `frontend/e2e/experiments.e2e.ts`,
      `limit`/`offset` on the prediction routes, pager in the web tab)
- [x] **5.4** Paginate datasets, model updates and version / calibration histories in
      both stores and in the workspace. Show owners the retained-data comparison and
      whether the guard allows approval. The guard still governs approvals.
- [x] **3.4** Grouped / time-ordered splits; leakage checks for repeated measurements
      (2026-12-04; engine, `POST /predictive/regression` and the Prediction screen;
      `docs/evaluation/SPLIT_VALIDATION.md`)
- [x] **3.4b** Group and time columns on stored datasets, so predictions from a dataset
      and model updates use the same splits (2026-12-04; contract fields on
      `ExperimentalDataset`, no migration: the column lives in the dataset's JSON)
- [ ] **3.4c** Groups within a time order; a between-group variance term so intervals
      are honest for a new group; real observation times and groups for approved
      observation rows
- [x] **3.5** End-to-end inert hydrogel case on a labelled synthetic dataset.
      [Reproduction and results](docs/evaluation/SYNTHETIC_HYDROGEL.md)
- [ ] **3.6** Use fitted rheology parameters and nozzle physics as inputs to a hybrid
      physical-statistical model (printability window)

## Next (Phase 1, in order; 1.2 and 1.6b need the user)

- [ ] **1.2** `LLMProvider` implementation with structured outputs, budget and cost
      accounting (acceptance: swappable by configuration; no provider name in domain code)
- [ ] **1.6b** Dense retrieval and hybrid fusion (sparse part done). Needs pgvector and
      an embedding provider: user decision
- [ ] **1.6c** Relevance threshold / abstention on weak matches, chosen on a larger
      labelled set (at least a few dozen queries over several articles, expert-reviewed)
- [x] **1.7** Reference verification: check DataCite DOIs after a Crossref miss. Report
      recorded withdrawals, unknown DOIs and service outages as distinct results.
- [ ] **1.8c** Resumable task execution and general orchestrator for the conceptual
      pipeline (needs 1.2).
- [ ] **1.9c** Frontend: after 1.2, assistant and evidence panel
      with visible fact / prediction / hypothesis distinction
- [ ] **1.10** Retrieval evaluation set with reported precision, recall and abstention
      (a 6-query smoke set exists; a real evaluation set does not)

## Backlog (later phases, see ROADMAP.md)

- [x] **Phase 4 first increment** Insulated-slab heat diffusion with a real API and web
      form, energy checks, and analytical and grid-refinement verification.
      [Simulation report](docs/evaluation/HEAT_DIFFUSION.md)

Reasoning and hypothesis engines · executable agents · epistemic and validation engines ·
model registry · Bayesian, causal and symbolic methods · simulation
and CFD import · viscoelastic models · computer vision · learning engine and digital twin ·
knowledge graph and further connectors · biofabrication benchmark · production hardening.

## Known defects / debt

- PostgreSQL does not auto-start after reboot (user decision pending)
- Project metadata, library records and task snapshots persist in PostgreSQL.
  Project sharing remains pending.
- Stored bibliographic records are not refreshed automatically (retractions appearing
  later are only seen when the work is saved again); orphaned `documents` rows are kept
- pgvector not installed (needed for 1.6)
- Connector cache is in-memory and per process
- "Peer reviewed" is inferred from the record type (Crossref, NLM), not verified
- PubMed records carry no abstract (EFetch XML not implemented); no NCBI API key support
- Documents linked only through a third record are not fused; enriched documents keep
  the provenance of the first source
- Default connector timeout (10 s) can be short for Europe PMC when it is slow
- Ingestion: paragraph-only split; no tables, formulae or references; fragments are
  per document (shared by every project holding it)
- Retrieval: lexical only, no relevance threshold, in-memory and PostgreSQL rank
  differently, evaluated only on a 6-query smoke set
- Crossref search is unfiltered relevance ranking; no quality or domain filtering
- Safety-policy error rates unmeasured; router accuracy unmeasured
- Assessment and monitoring still aggregate historical predictions and observations
- Predictive engine: intervals 1–2 points under nominal
  coverage in simulation; rows assumed independent; no experimental validation
- `review` decisions are refused because there is no human-approval queue
- Audit log is a single local file: no rotation, no external anchoring
