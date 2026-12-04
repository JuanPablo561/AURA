"""Single source of truth for what the system can actually do today.

Exposed through the API so that neither the UI nor any agent can claim a capability that
has not been implemented and tested. Update this file in the same change that alters a
component's real status.
"""

from sis.contracts import ImplementationStatus as S
from sis.contracts import SISModel


class Capability(SISModel):
    component: str
    status: S
    phase: int
    notes: str


CAPABILITIES: tuple[Capability, ...] = (
    Capability(component="contracts", status=S.IMPLEMENTED, phase=0,
               notes="22 primary entities, schema v1.0, JSON Schema export."),
    Capability(component="rest_api_v1", status=S.IMPLEMENTED, phase=0,
               notes="FastAPI + OpenAPI: projects, agents, capabilities, safety, intent, "
                     "rheology, regression with uncertainty, literature collection, task progress "
                     "and cancellation, heat diffusion simulation, audit."),
    Capability(component="audit_log", status=S.IMPLEMENTED, phase=0,
               notes="Append-only hash-chained JSONL with verification endpoint. Single "
                     "local file: no rotation, no external anchoring."),
    Capability(component="safety_governance", status=S.PARTIAL, phase=0,
               notes="API-key auth, project isolation, rule-based screening, hash-chained "
                     "audit log. No sandboxing, no OIDC, screening not benchmarked."),
    Capability(component="intent_router", status=S.PARTIAL, phase=0,
               notes="Keyword baseline; accuracy not measured."),
    Capability(component="agent_registry", status=S.INTERFACE_ONLY, phase=0,
               notes="6 agent declarations; no agent is executable."),
    Capability(component="mathematical_engine", status=S.PARTIAL, phase=0,
               notes="Unit conversion and dimensional checks only."),
    Capability(component="rheology_engine", status=S.PARTIAL, phase=0,
               notes="Steady-shear fits: Newtonian, power law, Bingham, Herschel-Bulkley, "
                     "Cross, Carreau-Yasuda. No viscoelastic models."),
    Capability(component="bioprinting_physics_engine", status=S.PARTIAL, phase=0,
               notes="Analytical power-law pipe flow, Reynolds and Peclet numbers only."),
    Capability(component="memory_engine", status=S.PARTIAL, phase=1,
               notes="Projects can be created, renamed and deleted. They persist in PostgreSQL "
                     "(Alembic migrations, SQL-enforced isolation) when SIS_DATABASE_URL is set; "
                     "in-memory fallback otherwise. "
                     "Project libraries store bibliographic records (metadata only, "
                     "deduplicated through any shared DOI/PMID/PMCID) and the full-text "
                     "fragments of ingested open-access articles. No "
                     "hypothesis "
                     "or semantic memory yet; stored records are refreshed only when "
                     "saved again."),
    Capability(component="cognitive_engine", status=S.INTERFACE_ONLY, phase=1,
               notes="LLMProvider interface defined; no provider connected."),
    Capability(component="knowledge_engine", status=S.PARTIAL, phase=1,
               notes="Connectors for Crossref (DOI), PubMed (PMID; no abstracts) and "
                     "Europe PMC (PMID, PMCID or DOI): lookup and search with retries, rate "
                     "limiting and cache. Works can be saved into a project library and one "
                     "work reached through several identifiers is stored once. Open-access "
                     "full text (Creative Commons only, via Europe PMC) can be ingested and "
                     "split into located paragraph fragments; table cells, formulae and "
                     "references are not extracted. Retrieval is lexical only (PostgreSQL "
                     "full-text search, scoped to one project's library): synonyms and "
                     "paraphrases are missed and weak matches are not filtered out. Measured "
                     "only on a 6-query smoke set (docs/evaluation/RETRIEVAL_BASELINE.md), "
                     "which is not a benchmark. No embeddings, no reranking, no RAG. A "
                     "deterministic literature flow chains search, saving, ingestion and "
                     "retrieval for one question, optionally as a cancellable background task. "
                     "PostgreSQL retains progress and reports after restart. Interrupted "
                     "collections require a new request. It collects text and does not answer, "
                     "summarise or judge relevance, and selection is the sources' own "
                     "ranking interleaved. "
                     "Connector search results are each source's own "
                     "relevance ranking, unranked by quality; \"peer reviewed\" is a "
                     "convention based on record type, not a verification."),
    Capability(component="reference_verification", status=S.PARTIAL, phase=1,
               notes="DOIs are checked in Crossref, then DataCite after a Crossref miss. "
                     "PMIDs are checked in PubMed. Reports existence, recorded "
                     "retraction or withdrawal, and optional title match. "
                     "Claim support is pending."),
    Capability(component="web_frontend", status=S.PARTIAL, phase=1,
               notes="Next.js interface for what the API really does: projects, library "
                     "(add by identifier, ingest, read stored text, remove), lexical search "
                     "and the literature flow (find candidates, choose, collect in the "
                     "background and cancel), steady-shear model fitting, regression with "
                     "uncertainty (predictions marked as such), per-project datasets with "
                     "stored predictions, recorded measurements and controlled model "
                     "updates (evaluate, approve or reject, switch version), and 1D heat "
                     "diffusion with temperature profiles and energy conservation. "
                     "Retrieved text "
                     "is shown apart from system statements, with its location and "
                     "licence. Assistant and evidence/hypothesis views are still planned. "
                     "Development-grade access: the user types an API key kept in the "
                     "browser tab. Component tests and Chromium browser tests are included."),
    Capability(component="reasoning_engine", status=S.PLANNED, phase=2, notes="Contracts only."),
    Capability(component="hypothesis_engine", status=S.PLANNED, phase=2, notes="Contracts only."),
    Capability(component="epistemic_engine", status=S.PLANNED, phase=2, notes="Contracts only."),
    Capability(component="validation_engine", status=S.INTERFACE_ONLY, phase=2,
               notes="Interface and report contract defined."),
    Capability(component="predictive_engine", status=S.PARTIAL, phase=3,
               notes="Scalar regression on small tables of continuous variables: mean "
                     "baseline, linear and quadratic least squares, exact Gaussian process "
                     "(at most 400 rows). Seeded held-out test set, cross-validated model "
                     "choice with a parsimony rule; with a group label per row whole groups "
                     "are held out, with a time value per row the latest rows are held out "
                     "and models are compared by predicting later rows from earlier ones; "
                     "replicates on both sides of a random split are reported. "
                     "MAE/RMSE/R2, observed interval coverage, "
                     "separate noise and mean uncertainty, extrapolation labels, refusal on "
                     "insufficient data. Verified against closed-form results and synthetic "
                     "data only; not validated on experimental data. Datasets can be stored per "
                     "project and predictions made from them are kept frozen (see "
                     "learning_engine); fitted models are not stored, they are recomputed "
                     "from the dataset and seed. A stored dataset records whether its rows "
                     "are independent, grouped or time-ordered, and predictions and model "
                     "updates made from it split accordingly. Groups and time order cannot "
                     "be combined, and neither changes the intervals, which stay row-level "
                     "and are too narrow for a new group when groups differ. Approved "
                     "observation rows count as one group each and as later than the "
                     "table. No categorical inputs, time-series, "
                     "Bayesian, symbolic, neural or physics-informed models."),
    Capability(component="causal_engine", status=S.PLANNED, phase=4, notes="Not started."),
    Capability(component="simulation_engine", status=S.PARTIAL, phase=4,
               notes="1D heat diffusion in a homogeneous insulated slab, with unit conversion, "
                     "temperature snapshots and a thermal energy check. Verified against "
                     "an analytical solution and grid refinement. Experimental validation "
                     "and external solver integration are pending."),
    Capability(component="cfd_integration", status=S.PLANNED, phase=4, notes="Not started."),
    Capability(component="computer_vision_engine", status=S.PLANNED, phase=4,
               notes="Not started."),
    Capability(component="learning_engine", status=S.PARTIAL, phase=5,
               notes="Registry, scoreboard and a controlled update of the data a model is "
                     "fitted to. Datasets are stored per project with a "
                     "content hash and a mandatory synthetic/experimental label. "
                     "Predictions made from them are frozen with a hash before any "
                     "observation; tampering is detected. Observed values are recorded "
                     "with unit conversion and compared with the prediction: error, bias, "
                     "interval coverage, and an exact binomial test (from 10 "
                     "observations) that flags intervals that miss too often. "
                     "Observations dated before the prediction are excluded. Usable "
                     "observations can be proposed as a candidate data version: it is "
                     "compared with the current one on observations neither was fitted "
                     "to, blocked when it does significantly worse or no longer fits "
                     "the accepted data, and takes effect only when the project owner "
                     "approves it with a written reason. Versions are numbered, "
                     "hash-checked on every use and can be rolled back. Monitoring of "
                     "the active version reports suspected drift over time (two "
                     "rank tests, from 12 observations) and an advisory "
                     "split-conformal factor for interval width (from 19 observations "
                     "at 95 %). The owner can apply that factor to the intervals of new "
                     "predictions of that version, with a reason, and withdraw it; "
                     "stored predictions are never changed and the factor assumes "
                     "future errors resemble past ones. Nothing is "
                     "learned automatically: no automatic proposals. The verdict "
                     "was checked on synthetic data only and has little power with few "
                     "observations. The web tab covers datasets, predictions, "
                     "measurements and model updates, with Chromium tests of each. "
                     "Datasets, predictions, observations, model updates, version history "
                     "and interval calibration history support pagination. Assessment "
                     "and monitoring still aggregate the relevant observations."),
    Capability(component="digital_twin_engine", status=S.PLANNED, phase=5, notes="Not started."),
    Capability(component="bioinformatics_engine", status=S.PLANNED, phase=6,
               notes="Not started."),
)
