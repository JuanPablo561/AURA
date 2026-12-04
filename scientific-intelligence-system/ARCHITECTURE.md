# Architecture

Status legend: **I** implemented · **P** partial · **IF** interface only · **PL** planned.

## 1. Shape of the system

A **modular monolith**: one Python package (`backend/sis`) with explicit internal
boundaries, no cross-module imports except through `sis.contracts` and `sis.interfaces`.
It is meant to be split into services only when load or team structure demands it
(ADR-0001).

```
apps/            thin entry points (api -> uvicorn factory, web -> Phase 1)
packages/
  contracts/     exported JSON Schema for non-Python consumers
backend/sis/
  contracts/     [I]  22 typed entities, schema v1.0
  interfaces.py  [I]  10 abstract ports (LLM, connectors, retrieval, models, ...)
  core/          [I]  settings (env-only secrets)
  api/           [I]  FastAPI routes, dependency container
  security/      [P]  API-key auth, rule-based safety policy
  governance/    [I]  hash-chained audit log
  connectors/    [P]  shared HTTP layer + Crossref, DataCite, PubMed, Europe PMC
  services/      [P]  reference verification, ingestion, retrieval, literature flow
  repositories/  [P]  PostgreSQL (SQLAlchemy) + in-memory project stores, one port
  migrations/    [I]  Alembic, hand-written revisions
  orchestration/ [P]  deterministic intent/domain router
  (frontend/     [P]  Next.js interface, outside backend/; reaches the API only through
                      its same-origin /sis proxy)
  agents/        [IF] agent registry (declarations only)
  engines/
    mathematical/   [P]  units + dimensional checks
    biofabrication/ [P]  rheology, bioprinting physics
    capabilities.py [I]  machine-readable honest status
    cognitive/      [PL] knowledge/ [PL] reasoning/ [PL] hypothesis/ [PL]
    predictive/     [P]  regression models, evaluation protocol, extrapolation labels
    simulation/     [P]  insulated 1D heat diffusion with energy check
    causal/ [PL] epistemic/ [PL]
    validation/     [PL] learning/ [PL] memory/ [PL] bioinformatics/ [PL]
datasets/ evaluations/ tests/ docs/ scripts/
```

## 2. Dependency rule

```
api ──> services/orchestration ──> engines ──> contracts
 │                   │                 │
 └──> security ──────┴──> governance ──┘      (nothing imports api)
```

`contracts` and `interfaces` depend on nothing inside SIS. Engines never import the API,
never import each other's internals, and never call an LLM for arithmetic.

## 3. Subsystems

| Subsystem | Today | Notes |
|---|---|---|
| Cognitive Engine | IF | `LLMProvider` port with structured-output method; no provider wired. |
| Scientific Knowledge Engine | P | Crossref, PubMed and Europe PMC literature connectors, with DataCite DOI verification after a Crossref miss. Project libraries, open-access JATS ingestion and project-scoped lexical retrieval. The deterministic literature flow (`services/literature_flow.py`) also runs as a cancellable background task. Dense retrieval, fusion, reranking and RAG are pending. |
| Scientific Reasoning Engine | PL | `ScientificArgument` contract exists (premises, evidence, assumptions, relations, limitations, alternatives). |
| Hypothesis Engine | PL | `Hypothesis` contract with falsifiability, confounders, revision history. |
| Predictive Intelligence Engine | P | Mean baseline, linear, quadratic and exact Gaussian-process regression behind `PredictiveModelInterface`. Seeded hold-out, cross-validated choice, test metrics, interval coverage and extrapolation (ADR-0007). The experiment registry stores frozen predictions and data versions. Fitted estimators are recomputed. |
| Causal Intelligence Engine | PL | Phase 4 (DoWhy, SCMs, DAGs). |
| Mathematical & Computational Engine | P | Units/dimensions now; algebra, ODE/PDE, statistics later. |
| Simulation Engine | P | `engines/simulation/heat_diffusion.py` implements one real model through a typed REST route. The general `SimulationBackend` port and external solver lifecycle remain open. |
| Advanced Biofabrication Engine | P | Rheology + nozzle physics implemented; CFD import, multimaterial, digital twin, imaging are later phases. |
| Epistemic Engine | PL | `EpistemicClass` enum in use by claims. |
| Scientific Validation Engine | IF | `ValidationEngine` port, `ValidationReport` with 7 explicit states and computational/experimental distinction. |
| Scientific Learning Engine | P | `services/experiments.py` + `ExperimentRepository`: stored datasets, predictions frozen before observation, observed results, predicted-vs-observed assessment with a calibration test. `services/model_updates.py`: human-approved, versioned, reversible update of the data a model is fitted to (ADR-0008). `services/monitoring.py`: drift tests and an advisory interval factor from scaled errors. No automatic update. |
| Scientific Memory Engine | P | Projects, library records, ingested full-text fragments and literature task snapshots in PostgreSQL with project isolation (ADR-0006). In-memory storage is available for local use. Embeddings and pgvector are pending. |
| Safety & Governance Engine | P | Mandatory screening + audit log; sandboxing and approval workflow pending. |

## 4. Request flow (implemented path)

```
HTTP request
  └─ authentication (API key; 503 if unconfigured, 401 if invalid)      [I]
     └─ safety screening of user text (BLOCK/REVIEW/ALLOW)              [P]
        └─ intent + domain classification (deterministic)               [P]
           └─ minimal component selection (conceptual | literature |
              computational pipelines)                                  [P]
              └─ engine execution (units -> model -> result contract)   [P]
                 └─ audit event (hash-chained)                          [I]
```

Steps still absent from the full specification pipeline (evidence retrieval and
assessment, reasoning, hypothesis generation, prediction, uncertainty, criticism,
verification, final output review, memory) exist as contracts and router step names only.
The router already refuses to activate expensive steps for simple conceptual questions.

## 5. Safety architecture

Three ideas make this independent of prompting:

1. **The policy is code**, not a persona (`security/policies.py`), and it is applied by
   the API before any work starts.
2. **Stage awareness**: the same text is judged differently as `user_input`,
   `tool_call`, `retrieved_content` or `final_output`. Instruction-like patterns inside
   *retrieved content* are blocked outright, because retrieved text is data.
3. **Sentence-level dual-use logic**: a hazard term alone is a recorded mention; a hazard
   term with an enabling verb in the same sentence is blocked; mixed enabling+protective
   wording goes to human review instead of being silently allowed or refused.

Every decision is a `SafetyAssessment` record with policy id, version, matched rules and
an input hash, and every block is written to the audit log.

## 6. Data flow for a computation (example: rheology fit)

```
JSON {values + unit strings + is_synthetic}
  -> Pint conversion to SI, dimensional check against the declared physical kind
  -> flow-curve validation (positivity, distinct points, finiteness)
  -> descriptive analysis (local log-log slopes -> qualitative behaviour)
  -> per-model bounded least squares on ln(viscosity) residuals
  -> linearised covariance -> parameter standard errors (+ identifiability warnings)
  -> AICc ranking + "statistically indistinguishable" set
  -> response: parameters, fit quality, validity conditions, warnings, selection caveat
```

Nothing in this path involves a language model, so results are reproducible and testable
against analytical solutions (`tests/scientific/`).

## 7. Contracts

`sis.contracts` holds the 22 primary entities of the specification, all with
`extra="forbid"`, ids, versions, timestamps and provenance. Invariants enforced by the
schemas themselves (not by prose) include: documents need a verifiable identifier; facts
need evidence; synthetic data must be labelled; uncertainty must name a method and carry
complete intervals; quantitative predictions must name a model version; qualitative
predictions cannot carry numbers; frozen predictions detect tampering.

Export for other languages: `scripts/export_schemas.py` → `packages/contracts/jsonschema/`.

## 8. Deferred by design

Kubernetes, microservices, a graph database, GPU inference, Celery/Redis queues, MLflow
and DVC are **not** present. Each will be introduced only with a demonstrated need and an
ADR (ADR-0001, ADR-0002).
