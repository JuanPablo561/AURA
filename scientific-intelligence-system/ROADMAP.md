# Roadmap

Each phase lists its acceptance criteria. A phase is not started while its dependencies
are unimplemented, and no phase is "done" without executed tests.

## Phase 0 — Architecture and foundation ✅ complete (2026-12-03)

- [x] Environment inspected (Python 3.15.0, Node 24; no Git/Docker/PostgreSQL available)
- [x] Requirements, architecture, data-flow and contracts documented
- [x] 22 primary contracts, schema v1.0, with enforced scientific invariants
- [x] 10 abstract interfaces (ports)
- [x] Security boundaries: fail-closed API-key auth, project isolation, rule-based
      biosafety and prompt-injection screening, hash-chained audit log
- [x] Minimal runnable base: FastAPI v1 + OpenAPI, deterministic router, two real
      scientific engines (rheology, nozzle physics), unit/dimension engine
- [x] Test suite: 100 tests across unit / integration / scientific / security — all passing
- [x] CI workflow, ADRs, honest capability registry

## Phase 1 — Scientific research MVP (in progress)

**Depends on:** Phase 0.

- [x] PostgreSQL, SQLAlchemy models, Alembic migrations, SQL repository behind the port
      (done 2026-12-03 for projects: data survive a restart; the whole API suite passes
      against the database; project libraries with `documents` / `project_documents`
      added the same day, migration 0002). Still open here: pgvector and evidence tables,
      which arrive with the retrieval items below
- [ ] One configurable `LLMProvider` implementation with structured outputs, budget and
      token accounting (acceptance: provider swappable by configuration, no provider name
      in business logic, cost recorded per request)
- [x] Connectors: PubMed, Europe PMC, Crossref via official APIs (**all three done
      2026-12-03**, with recorded fixtures and opt-in live tests), with cache, retries,
      timeouts, rate limits, normalisation and deduplication (acceptance: a missing
      identifier returns `None`, never an invented record; recorded HTTP fixtures in CI
      plus a clearly marked live smoke test)
- [ ] Document ingestion + hybrid retrieval (dense + sparse + metadata + reranking), every
      fragment keeping source, identifier, location, date (**ingestion of open-access
      full text and sparse retrieval done 2026-12-03**; dense retrieval, fusion and
      reranking open)
- [x] Bibliographic reference verification against Crossref, DataCite and PubMed,
      with retraction, withdrawal and preprint information where the source records it
- [ ] Minimal orchestrator executing the conceptual and literature pipelines
      (**deterministic literature flow done 2026-12-03**: collection and retrieval only;
      no synthesis, no conceptual pipeline, no general orchestrator)
- [ ] (**interface for projects, library, search and literature flow done 2026-12-03**;
      assistant and fact / prediction / hypothesis views open)
      Project-scoped memory; Next.js frontend with projects, assistant, literature
      explorer and a visible fact / prediction / hypothesis distinction
- [ ] Retrieval evaluation set with reported precision/recall and abstention rate

## Phase 2 — Scientific reasoning

- [ ] First executable agents (Research Director, Literature Research, Hypothesis
      Generation, Scientific Critic, Evidence Verification) with contracts, budgets,
      iteration limits and activity logs
- [ ] Hypothesis engine: competing hypotheses, evidence for and against, assumptions,
      confounders, falsifiability, versioning
- [ ] Epistemic engine classifying every statement and checking claim–evidence match
- [ ] Validation engine with the 7 explicit states wired into responses
- [ ] Benchmark: seeded-error detection rate, claim–source correspondence, abstention

## Phase 3 — Predictive intelligence

First increment done 2026-12-03, ahead of phase order (ADR-0007): the remaining Phase 1
items wait for the user and this work does not depend on them.

- [ ] Model registry (open); linear/non-linear regression and Gaussian processes
      (**done 2026-12-03** on NumPy/SciPy: linear, quadratic, exact GP up to 400 rows)
- [ ] Train/test discipline and baseline comparison (**done 2026-12-03**); leakage
      checks for grouped or repeated measurements (**done 2026-12-04** for submitted
      tables and stored datasets: grouped and time-ordered splits, replicate warning)
- [ ] Uncertainty quantification (**noise vs fitted-mean uncertainty done 2026-12-03**;
      structural/model-form uncertainty open)
- [x] Extrapolation detection against the training domain (ranges + joint cloud)
- [x] Prediction freezing before observation (stored frozen, tamper-checked, 2026-12-03)
- [x] **End-to-end scientific case**: elastic modulus of an inert hydrogel analogue
      from a labelled synthetic dataset, fixed seeds and a reproducible report.
      [Synthetic hydrogel report](docs/evaluation/SYNTHETIC_HYDROGEL.md)
- [x] Reported metrics: MAE/RMSE/R², interval coverage, calibration gap (2026-12-03)

## Phase 4 — Advanced scientific computation

- [ ] Bayesian models (PyMC), causal inference (DoWhy), symbolic regression (PySR),
      Monte Carlo, sensitivity analysis, uncertainty propagation
- [x] 1D insulated heat diffusion with analytical verification, grid refinement,
      energy conservation checks, API and web interface.
      [Heat diffusion report](docs/evaluation/HEAT_DIFFUSION.md)
- [ ] Simulation backends behind `SimulationBackend`; import and analysis of external CFD
      results (VTK/VTU/XDMF/HDF5/STL/STEP), mesh independence and conservation checks
- [ ] Multimaterial/microfluidic advection–diffusion analysis and cross-section
      visualisation
- [ ] Viscoelastic constitutive models (Maxwell, Kelvin–Voigt) on oscillatory data
- [ ] Scientific computer vision (segmentation, porosity, CAD-vs-print comparison)

## Phase 5 — Scientific learning

- [x] Experiment registry; predicted-vs-observed comparison and error metrics
      (**done 2026-12-03**, API and project tab: stored datasets, frozen predictions, observations,
      assessment with calibration test)
- [x] Controlled model updates: candidate evaluation, approval, versioning, rollback
      (**done 2026-12-03**, API and project tab; a model version is a data version)
- [x] Drift detection (**done 2026-12-03**, advisory; rank tests on scaled errors)
- [x] Applying recalibrated intervals under approval (**done 2026-12-04**). No automatic
      change to any LLM's weights, by design
- [x] Page datasets, model updates, version history and interval calibrations.
      Show the retained-data guard and its effect before an owner decides.
- [ ] Digital twin engine (geometry, materials, calibration state, update history)

## Phase 6 — Knowledge expansion

- [ ] Specialised biofabrication corpus and ontology from legally accessible sources
- [ ] Further connectors (OpenAlex, UniProt, PDB, PubChem, ClinicalTrials.gov, bioRxiv,
      medRxiv); knowledge graph; authorised bioinformatics tools under risk review
- [ ] Remaining specialised agents (rheology, CFD, microfluidics, imaging, digital twin…)

## Phase 7 — Production and academic validation

- [ ] Performance work, OIDC/session auth, code sandboxing, load tests
- [ ] Biofabrication benchmark (spec section 2.1.13) with published results, negative
      results included
- [ ] Independent review by domain researchers; pilot deployment; user documentation
