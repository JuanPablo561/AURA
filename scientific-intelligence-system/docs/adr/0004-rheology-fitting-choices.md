# ADR-0004 — Log-viscosity residuals and AICc ranking for constitutive fits

- **Status:** accepted
- **Date:** 2026-12-03

## Context

Flow-curve data span decades of shear rate and viscosity. Candidate models have 1 to 5
parameters, so a raw goodness-of-fit comparison always favours the richest model, and
fitting on linear residuals lets the highest-viscosity points dominate.

## Decision

1. Fit by bounded least squares on `ln(viscosity)` residuals, which weights relative
   rather than absolute error — appropriate when measurement error is roughly
   proportional to the value.
2. Rank models by **AICc** (corrected for small samples) and report ΔAICc, naming every
   model within ΔAICc < 2 as statistically indistinguishable from the best.
3. Report parameter standard errors from the linearised covariance `s²(JᵀJ)⁻¹`, and
   suppress them when `JᵀJ` is ill-conditioned, saying the parameters are not jointly
   identifiable.
4. Refuse to fit a model when the data have fewer than `k + 3` points, instead of
   returning meaningless parameters.
5. Floor the residual sum of squares before computing AICc, so noise-free synthetic data
   do not produce `-inf` and spurious preference for complex models.
6. Warn when a fitted yield stress is negligible against the lowest measured shear stress,
   when a parameter sits on a bound, when its relative standard error exceeds 50 %, and
   when the data cover less than one decade of shear rate.

## Consequences

The engine prefers the simplest adequate model and says so with a caveat that AICc
selection is about these data and this shear-rate range, not physical truth. Standard
errors are local and assume the model is correct — stated in the module docstring and in
the response. Alternatives such as BIC or cross-validation remain open; cross-validation
is the better choice once datasets are larger, and can be added behind the same response
contract.

## Assumption flagged for the user

Proportional measurement error is assumed. If a dataset has absolute error instead,
residual weighting should change; a `residual_space` field is already in the response so
the choice is explicit rather than hidden.
