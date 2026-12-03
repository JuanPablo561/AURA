# Changelog

All notable changes to this project. Format based on Keep a Changelog; versions follow
semantic versioning once a public API is declared stable.

## [Unreleased] — Phase 1 MVP work (2026-12-03)

### Added

- Mixed DOI and PMID reference verification through Crossref and PubMed. Existing DOI
  request and result fields are supported.
- Project renaming for project owners through `PATCH /api/v1/projects/{id}` and the web
  workspace.
- PostgreSQL literature task snapshots in migration `0006`, including progress and
  final reports. A lost worker leaves an interrupted record. Retrying is explicit.
- Cooperative literature task cancellation and restoration of the task view within
  the same browser tab.
- Steady-shear rheology screen with a labeled synthetic example, unit inputs, AICc
  comparison, standard errors and fit validity conditions.
- Playwright Chromium tests for authentication, projects and the rheology example.

## Phase 1.8b / 1.9b — Choosing works, background collection, deleting projects (2026-12-03)

### Added
- `POST /projects/{id}/literature-flow/candidates`: searches the sources and lists the
  candidates (a work found by several sources appears once), marking those already in
  the library. Saves nothing.
- `selected_keys` on the literature flow: exactly the chosen works are saved instead of
  the first `max_documents`. Keys the sources no longer return are reported in
  `selection_not_found`, never silently dropped.
- `POST /projects/{id}/literature-flow/tasks` (202) and `GET .../tasks/{task_id}`: the
  flow runs in the background and reports its stage and progress; the finished task
  carries the same report as the synchronous endpoint, or the error.
- `DELETE /projects/{id}` (owner only) and `MemoryRepository.delete_project` on both
  repositories. Works and their ingested text are shared between projects and are kept.
- Interface: the literature tab is now "find candidates, choose, collect" with live
  progress; nothing is pre-selected. Projects can be deleted after a confirmation.
- Interface component tests (jsdom + Testing Library) for the literature panel,
  including that retrieved text is rendered as text and never as markup.

### Known limitations
- Background tasks live in server memory: a restart loses them (what they had already
  saved stays saved). One task runs at a time; no cancellation, timeout or retry.
  Reloading the page loses track of a running task.
- Component tests run in a simulated DOM. There are still no tests in a real browser
  (that needs a browser download of a few hundred MB, not done without asking).
- Deleting a project does not delete works that no project references any more.

## Phase 1.9a: web interface (2026-12-03)

### Added
- `frontend/`: Next.js 16 / React 19 / strict TypeScript interface over the existing API.
  Key gate (key kept in the browser tab's session storage, sent only as a header),
  projects, library (add by DOI/PMID/PMCID, ingest open-access text, read stored
  passages, remove), lexical search and the literature flow, and the server's capability
  list. Requests go through a same-origin `/sis` proxy, so the API needs no CORS and can
  stay on loopback; the proxy timeout is raised to 5 minutes for the literature flow.
- Retrieved article text is rendered as plain text in a serif face with its section,
  position and licence in a margin; everything the system itself states is in a sans
  face. Publication type is named ("Journal article") without asserting peer review.
- 20 unit tests (`npm test`) for request building, error reading and formatting.

### Known limitations
- No automated browser tests: the screens were checked by hand against the real backend.
- No assistant, evidence/hypothesis views or rheology screens. English only.
- Development-grade access (a typed API key); not meant to be exposed beyond localhost.
- ESLint is not configured; type checking and the production build are the static checks.

## Phase 1.8a: deterministic literature flow (2026-12-03)

### Added
- `services/literature_flow.py` and `POST /api/v1/projects/{id}/literature-flow`: for one
  question, search Crossref, Europe PMC and PubMed; select candidates round-robin in the
  sources' own rank order up to `max_documents`, merging a work found by several sources;
  save them into the project library; ingest open-access full text under the existing
  gate; return the fragments that share terms with the question, grouped by document,
  with per-source status, per-document full-text outcome and warnings (retracted,
  preprint, peer review unknown, safety-flagged text). No LLM: nothing is summarised.
- Outage handling: a source that cannot be consulted is reported and the flow continues
  (`complete: false`); after two consecutive Europe PMC outages the remaining full texts
  are not attempted; all sources down answers 503 and changes nothing.
- `scripts/record_flow_fixtures.py`: runs the real flow and records only the Europe PMC
  answers not yet on disk (5 record look-ups, excerpts of 2 CC BY articles with
  attribution files).

### Fixed
- Crossref search returned an empty list when supplementary-file ("component") records
  filled the requested rows, although thousands of works matched (found by the live
  smoke test). The connector now requests five rows per wanted result and cuts after
  filtering. If supplements fill even those rows, fewer results than asked are returned.
  The Crossref search fixture was re-recorded with the request the connector now makes.

### Known limitations
- Synchronous request: the first live run took 70 s (Europe PMC full texts); a repeat
  took 0.1 s. No background task or progress yet.
- The user cannot yet choose which candidates to save: selection is the interleaved
  source ranking, which is not a relevance or quality judgement.
- The question is sent verbatim to each source; no query reformulation.

## Phase 1.6a: sparse retrieval over ingested full text (2026-12-03)

### Added
- `MemoryRepository.search_fragments`: lexical search restricted, inside the query, to
  the documents of one project's library. PostgreSQL: generated `tsvector` column + GIN
  index (migration `0005`, which also indexes fragments ingested earlier), any-term
  matching and cover-density ranking. In-memory: BM25 (`repositories/lexical.py`).
- `services/retrieval.py`: `LibrarySparseRetrieval`, the first implementation of the
  `RetrievalEngine` port, and deterministic ranking metrics.
- API: `GET /api/v1/projects/{id}/search?q=&limit=` — safety-screened, audited, returns
  each fragment with its document, location and score, says how much of the library has
  full text, reports an empty result as such, and warns when a result comes from a
  retracted publication.
- Labelled smoke set (`tests/evaluation/retrieval_queries.json`),
  `scripts/evaluate_retrieval.py` and `docs/evaluation/RETRIEVAL_BASELINE.md` with the
  measured numbers. 28 new tests (265).

### Measured (6-query smoke set, 18 fragments — not a benchmark)
- PostgreSQL: precision@3 0.40, recall@5 0.63, MRR 0.90, abstentions 1/1.
- In-memory: precision@3 0.33, recall@5 0.63, MRR 0.75, abstentions 1/1.

### Limitations
- Lexical only, English stemming only: no synonyms, paraphrases or other languages.
- No relevance threshold: any fragment sharing one term is returned, so results beyond
  the first few are often weak. The system abstains only when nothing matches.
- The two repositories rank differently; only PostgreSQL is the production path.
- Scores order the results of one query; they are not probabilities.

## Phase 1.5: open-access full-text ingestion (2026-12-03)

### Added
- `services/jats.py`: deterministic paragraph-level splitter for JATS XML (abstract, body
  paragraphs, lists, figure and table captions), each passage keeping its chain of section
  titles and ordinal. External XML is parsed with `defusedxml` (new dependency).
- `services/ingestion.py`: ingests a library document's full text from Europe PMC only
  if the record says open access, held in Europe PMC, with a Creative Commons licence.
  Fragments are stored as `ScientificEvidence` with document, identifier, location,
  retrieval date and licence; each is screened by the safety policy as retrieved content
  and flagged text is kept but labelled. Deterministic fragment ids make re-ingestion
  idempotent. The stored document learns its PMCID and licence.
- `EuropePmcConnector.describe` / `full_text_xml`; `HttpClient.get_text`.
- Migration `0004` (`document_fragments`); port methods `get_library_entry`,
  `replace_fragments`, `list_fragments`, `count_fragments` on both repositories.
- API: `POST /api/v1/projects/{id}/documents/{document_id}/fulltext` (409 with a reason
  when refused) and `GET .../fragments` (paged), both audited and project-isolated.
- Recorded fixture: excerpt of a real CC BY article (attribution in
  `tests/fixtures/europepmc/fulltext.json`). 21 new offline tests (237), 1 new live test (4).

### Fixed
- Found by the live recording: the HTTP client always sent `Accept: application/json`,
  which Europe PMC's XML endpoint rejects with 406. Text requests now ask for XML.
- Found by the new tests: adjacent block elements (list items) were glued without a space.

### Limitations
- Europe PMC answers HTTP 500 both for outages and for articles without full text, so
  availability is read from the record first and a failing full-text call is always
  reported as "could not be consulted".
- Paragraph is the only unit: long paragraphs are not sub-split. Table cells, formulae
  (shown as "[formula]"), figures, supplementary files, footnotes and references are not
  extracted. Front/back statements that Europe PMC places in the body (funding,
  conflicts of interest) are ingested as ordinary sections.
- Fragments belong to the document, not the project: every project holding the document
  sees the same fragments. They can be listed but not searched yet.
- Only Europe PMC's open-access subset; no PDF parsing; no publisher sites.

## Phase 1.4: PubMed and Europe PMC connectors (2026-12-03)

### Added
- `connectors/pubmed.py` (NCBI E-utilities ESearch + ESummary) and
  `connectors/europepmc.py` (Europe PMC REST): lookup and search mapped to
  `ScientificDocument` with provenance; retraction and preprint detection. Europe PMC
  accepts a PMID, a PMCID or a DOI and returns PMCID and licence for open-access records.
- `connectors/identifiers.py` (PMID/PMCID syntax; `InvalidDoiError` is now an
  `InvalidIdentifierError`) and `connectors/pubtypes.py` (one documented convention for
  NLM publication types; editorials, letters, comments and errata are not labelled peer
  reviewed).
- One work, several sources: migration `0003` adds `document_identifiers`; a document is
  recognised through ANY shared identifier. A record from a second source enriches the
  stored one (missing identifiers, year, journal, abstract, licence, retraction flag)
  without rewriting its title or authors.
- API: `GET /api/v1/literature/{source}/works/{identifier}` and `.../{source}/search` for
  `crossref`, `pubmed`, `europepmc` (the Crossref URLs are unchanged). The library accepts
  `{"doi"}`, `{"pmid"}` or `{"pmcid"}` (exactly one).
- `scripts/record_literature_fixtures.py` (resumable) and 12 recorded fixtures; a single
  replay transport for the three sources. 25 new offline tests (216) and 2 new live tests (3).

### Limitations
- PubMed records have no abstract (ESummary does not return them) and abbreviated author
  names. No NCBI API key support. No full-text retrieval from Europe PMC yet.
- Absence from PubMed/Europe PMC is not evidence that a work does not exist: both cover
  the life sciences only.
- Two stored documents that prove to be the same work only through a third record are
  not fused. Provenance of an enriched document remains that of the first source.
- Reference verification still checks DOIs against Crossref only.
- Europe PMC was intermittently slow or returning 503 while this was built; the default
  10 s timeout can be too short for it (`SIS_CONNECTOR_TIMEOUT_SECONDS`).

## Phase 1.5a: project document libraries (2026-12-03)

### Added
- `ProjectLibraryEntry` contract; `MemoryRepository.save_document / list_documents /
  remove_document`, implemented by both the in-memory and the PostgreSQL repository.
- Migration `0002`: tables `documents` (one row per work, unique `identifier_key`) and
  `project_documents` (library membership, cascades with the project).
- `repositories/documents.py`: one shared definition of document identity
  (DOI, case-insensitive → PMID → PMCID) and of how a newer retrieval refreshes a stored
  record (identity kept, version incremented only when metadata really changed).
- API: `POST / GET /api/v1/projects/{id}/documents`, `DELETE .../documents/{document_id}`.
  The client sends only a DOI; the record always comes from Crossref at save time, so a
  bibliographic record cannot be forged through the API. All three are audited and
  return 404 for projects the caller cannot access.
- 21 new tests (191 offline in total), each repository test running against both stores.

### Fixed
- Found by the new tests before release: the same DOI written with different letter case
  was treated as changed metadata and bumped the document version. DOIs are now compared
  case-insensitively when merging.

### Limitations
- Metadata only: no full text, chunks or embeddings. Stored records are not re-checked
  automatically (a later retraction is only picked up when the work is saved again).
- Removing a work from the last library that holds it leaves its row in `documents`.
- The only source is still Crossref.

## Phase 1.3: Crossref connector and reference verification (2026-12-03)

### Added

- `connectors/http.py`: shared HTTP client with timeouts, bounded retries and backoff,
  `Retry-After` handling (gives up instead of blocking on long waits), client-side rate
  limiting and a TTL cache. A 404 returns `None`; an outage raises
  `ConnectorUnavailableError` — the two are never conflated, and failures are not cached.
- `connectors/crossref.py`: DOI normalisation and validation, lookup, bibliographic
  search, mapping to `ScientificDocument` with provenance and retrieval time; detection of
  preprints and of retraction/withdrawal notices; supplementary-file records dropped from
  search. No contact address is sent unless `SIS_CONNECTOR_CONTACT_EMAIL` is set.
- `services/references.py` and `POST /api/v1/references/verify`: per-reference status
  `found`, `found_retracted`, `found_title_mismatch`, `not_found`, `invalid_identifier`,
  `source_unavailable`, with a deterministic title-similarity score.
- `GET /api/v1/literature/crossref/works/{doi}` and `/literature/crossref/search`
  (search text is safety-screened before any external call).
- Fixtures recorded from the live API by `scripts/record_crossref_fixtures.py`; a replay
  transport that raises on any unrecorded request so offline tests cannot reach the
  network; `live` pytest marker for opt-in real-network tests.
- 170 offline tests and 1 live test passing; ruff and `mypy --strict` clean (41 files).

### Known limitations

Crossref only. Existence is not support: claim–source correspondence is not checked.
"Peer reviewed" is inferred from the record type. Retraction detection depends on
publishers depositing notices. Documents are not stored. DOIs registered elsewhere
(e.g. DataCite) report as not found.

## Phase 1.1: PostgreSQL persistence (2026-12-03)

### Added

- `SqlRepository` (PostgreSQL) behind the existing `MemoryRepository` port; project access
  is filtered inside the SQL query (owner or member), with membership in its own indexed
  table.
- Hand-written Alembic migration `0001` (`projects`, `project_members`), `alembic.ini`,
  and helpers to upgrade/downgrade programmatically.
- Startup schema check: the API refuses to start when the database is not at the latest
  migration, and never migrates itself.
- `/health` reports the storage backend (`postgresql` or `memory`).
- Settings `SIS_DATABASE_URL` and `SIS_TEST_DATABASE_URL`; tests refuse any database whose
  name does not end in `_test` and ignore the developer's `.env`.
- The whole API test suite now runs against both repositories; new persistence tests cover
  loss-free round trip, restart survival, SQL isolation, duplicates, ORM/migration drift,
  downgrade/upgrade and startup on an unmigrated database. 122 tests passing.
- CI: PostgreSQL 17 service container. Docs: ADR-0006, docs/operations/POSTGRES.md.

### Fixed

- Timestamps read from PostgreSQL came back in the session time zone, so the API
  representation of a project changed after a restart. They are now normalised to UTC on
  read. Found by the dual-backend restart test.
- `mypy` could not load in the original environment (path too long for its compiled
  extension). The virtual environment now lives at a short path; `mypy --strict` passes on
  all 36 source files.

### Known limitations

Only projects are persisted; no update/delete operations; pgvector not installed; the
local PostgreSQL does not start automatically after a reboot.

## [0.1.0] — 2026-12-03 — Phase 0: architecture and foundation

### Added

- **Contracts** (`backend/sis/contracts/`): 22 primary entities, schema v1.0, with
  invariants enforced in the schemas — documents require DOI/PMID/PMCID, evidence-backed
  facts require evidence, synthetic datasets must be labelled, uncertainty must name a
  reproducible method and carry complete intervals, quantitative predictions must name a
  model version, qualitative predictions cannot carry numbers, predictions can be frozen
  with a tamper-detecting content hash.
- **Interfaces** (`backend/sis/interfaces.py`): `LLMProvider`, `EmbeddingProvider`,
  `ScientificDataConnector`, `RetrievalEngine`, `ScientificAgent`,
  `PredictiveModelInterface`, `SimulationBackend`, `ValidationEngine`, `MemoryRepository`,
  `SafetyPolicy`.
- **Security**: fail-closed API-key authentication with roles and constant-time
  comparison; project isolation that does not leak the existence of other projects;
  stage-aware rule-based biosafety and prompt-injection policy applied before any work.
- **Governance**: append-only, hash-chained audit log with a verification endpoint.
- **Mathematical engine**: unit conversion and dimensional consistency checks (Pint) for
  nine physical kinds.
- **Rheology engine**: Newtonian, power law, Bingham, Herschel–Bulkley, Cross and
  Carreau–Yasuda fits on log-viscosity residuals, with linearised parameter standard
  errors, identifiability and bound warnings, flow-curve description, AICc ranking and an
  explicit "statistically indistinguishable" set.
- **Bioprinting physics engine**: analytical power-law pipe flow (Rabinowitsch–Mooney),
  Metzner–Reed Reynolds number, Péclet number, with simplifications reported in the result.
- **Orchestration**: deterministic intent/domain router selecting the minimal pipeline, so
  conceptual questions do not trigger retrieval or computation.
- **Agents**: registry with 6 declared specifications (responsibility, authorised tools,
  schemas, restrictions, budgets, termination conditions), all marked not executable.
- **API**: FastAPI v1 with OpenAPI — projects, agents, capabilities, safety screening,
  intent classification, rheology fitting, nozzle flow, audit read and verify.
- **Capability registry** exposed over the API as the single source of truth for status.
- **Tests**: 100 tests across unit, integration, scientific and security suites, all
  executed and passing; scientific tests verify exact parameter recovery, a
  mass-conservation integral and the Hagen–Poiseuille limit.
- **Documentation**: README, ARCHITECTURE, ROADMAP, TASKS, SECURITY, CLAUDE,
  docs/DEVELOPMENT_STATE, docs/security/SAFETY_POLICY, five ADRs; GitHub Actions workflow.

### Changed during Phase 0

- The rheology engine now warns when a fitted yield stress is negligible against the
  lowest measured shear stress, instead of silently reporting a spurious `tau_0`. Found by
  a failing test; the engine was fixed rather than the test.

### Known limitations

No persistence, no LLM provider, no literature connector, no frontend, no executable
agent, no predictive model. `mypy` could not run in this environment (long-path failure).
Safety-policy and router accuracy are unmeasured. See docs/DEVELOPMENT_STATE.md.
