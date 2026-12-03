# Development state

**Date:** 2026-12-03 · **Phase 0**, **1.1 (persistence)**, **1.3–1.5 (connectors, project libraries, open-access ingestion)** **1.6a (sparse retrieval)**, **1.8a (deterministic literature flow)** and **1.9a (web interface)** and **1.8b/1.9b (choosing works, background collection, project deletion)** complete ·
**Current increment:** PMID verification, project renaming, persistent task status and
cancellation, the rheology workspace and Chromium tests.

The current increment was checked on Linux with Python 3.12, Node 24 and PostgreSQL
17. The original Windows setup and its verification are recorded below.

## Current checks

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

## Open blockers and limitations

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
12. **Nozzle physics** is an idealised analytical model, verified against its exact
    solution and a mass-conservation integral, **not** against experiments.
13. **CI workflow has never run** (no Git remote). It is written, not proven.

## Decisions taken without asking (assumptions)

See `docs/adr/`. Since Phase 0: PostgreSQL 17.6 rather than 18 (extension compatibility);
portable per-user install on port 5433 rather than a system service; documents/evidence
tables deferred until a connector fills them; the application refuses to start on an
unmigrated database instead of migrating itself (ADR-0006).

## Recommended next increment

Everything that can be built without a decision from the user and without an LLM is now
a small refinement. The larger steps each need something from the user:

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
