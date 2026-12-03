# ADR-0001 — Modular monolith with one domain package

- **Status:** accepted
- **Date:** 2026-12-03

## Context

The specification sketches both `apps/api/` and `backend/`, which invites duplicated
models and import cycles. The environment has no Docker, no database server and 16 GB of
free disk; there is one developer and no load requirement yet.

## Decision

One domain package, `backend/sis`, holding contracts, interfaces, engines, security,
governance and the API routes. `apps/` contains entry points only (a uvicorn factory
command, and later the Next.js app). Internal boundaries are enforced by an import rule:
modules may import `sis.contracts` and `sis.interfaces`, nothing imports `sis.api`, and
engines do not import each other's internals.

## Consequences

Simple to run, test and reason about; no network boundary to debug. Splitting into
services later means extracting an engine behind the port it already implements. The
import rule is currently a convention checked in review, not by a linter — adding an
import-linter check is a small follow-up.

## Alternatives considered

Microservices from the start (rejected: no scaling need, large operational cost, and it
would slow the scientific work this project exists for). A `src/` flat layout (rejected:
hides the engine boundaries the specification cares about).
