# ADR-0003 — `PredictiveModel` is a descriptor; the port is `PredictiveModelInterface`

- **Status:** accepted
- **Date:** 2026-12-03

## Context

The specification asks for both a contract named `PredictiveModel` (an entity with an id,
version, training datasets, assumptions and validity domain) and an abstract interface
named `PredictiveModel`. One name cannot be both without confusion at import sites.

## Decision

The Pydantic entity keeps the specified name `PredictiveModel` and acts as the registry
descriptor — what is stored, versioned and referenced from a `Prediction`. The abstract
class is `PredictiveModelInterface` and carries a `descriptor` property returning that
entity.

## Consequences

Serialised payloads and endpoints use the specified name. An executable model always
carries its descriptor, so a prediction can never reference a model whose version and
validity domain are unknown. One deviation from the specification's naming, recorded here.
