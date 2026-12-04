# ADR-0002 — Install dependencies per phase, not up front

- **Status:** accepted
- **Date:** 2026-12-03

## Context

The specification lists PyTorch, GPyTorch, PyMC, DoWhy, PySR, BoTorch, Biopython, MLflow,
DVC, LangGraph, PostgreSQL, Redis and more. Installing them now would cost several GB on a
machine with 16.2 GB free, slow CI, and create an illusion of capability: an import is not
an implementation.

## Decision

Phase 0 installs seven runtime dependencies (FastAPI, Pydantic, pydantic-settings,
uvicorn, NumPy, SciPy, Pint) and four dev tools (pytest, httpx, ruff, mypy). Each later
dependency is added in the phase and the pull request that actually uses it, declared in
`pyproject.toml` optional groups.

## Consequences

Fast install and CI; the dependency list is an honest signal of what exists. Phase
transitions include an install step. Versions must be checked for compatibility when
added — Python 3.15 is recent and some scientific wheels may lag, which is itself worth
discovering per dependency rather than all at once.
