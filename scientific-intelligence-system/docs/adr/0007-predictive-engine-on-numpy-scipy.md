# ADR-0007 — First predictive engine on NumPy/SciPy, started before Phase 1 closes

- **Status:** accepted
- **Date:** 2026-12-03

## Context

The roadmap puts the predictive engine in Phase 3 and names GPyTorch for Gaussian
processes. The two open Phase 1 items that everything else was waiting for are blocked on
things only the user can provide: an LLM API key (1.2) and a pgvector binary plus an
embedding provider (1.6b). The predictive engine depends on neither: it needs only the
contracts and ports from Phase 0. The development interpreter is Python 3.15, for which
PyTorch-based stacks are a large, uncertain install.

## Decision

1. Start the predictive engine now, as an exception to phase order, because its real
   dependencies (contracts, unit engine, API, audit) are complete and the blocked items
   are not among them.
2. Implement it on NumPy/SciPy only, already dependencies: polynomial least squares and
   an exact Gaussian process (squared-exponential ARD kernel, analytic marginal-likelihood
   gradient, L-BFGS-B with seeded restarts, at most 400 rows). No new dependency.
3. Fix the evaluation protocol in code, not in prose: a seeded held-out test set that is
   never used for selection; cross-validation on the training rows; test metrics
   reported next to a mean baseline.
4. Choose the model with a **paired one-standard-error rule**: start from the lowest
   cross-validated MSE and prefer any simpler model whose row-wise squared errors are not
   worse by more than one standard error of the difference. A fixed 5 % tolerance was
   tried first and rejected: on pure-noise data it let the Gaussian process win on a
   chance improvement (caught by a scientific test).
5. Refuse instead of guessing: fewer than 10 rows, a constant input or a constant output
   return an explicit "insufficient data" error.
6. The endpoint is stateless, like the rheology endpoint. Persistence (datasets, model
   registry, frozen `Prediction` records) is a separate increment.

## Consequences

- No GPU, no large downloads; results are reproducible bit-for-bit for a given seed.
- Exact GP cost is cubic in rows, hence the 400-row limit; larger data need a sparse
  method or a library, to be decided with an ADR when a real dataset requires it.
- GP hyperparameters are point estimates, so intervals are somewhat narrow on small
  data: the simulation study measured 0.93–0.94 observed coverage for a nominal 0.95
  (docs/evaluation/PREDICTIVE_VALIDATION.md). This is reported, not hidden.
- GPyTorch, PyMC and PySR remain options for Phase 3/4; nothing here prevents them,
  since models sit behind `PredictiveModelInterface`.
