# Predictive engine — what has been verified, and what has not

**Date:** 2026-12-03 · **Engine version:** 0.1.0 · **Status:** implemented, verified
computationally on synthetic data, **pending external validation** on experimental data.

Every number below was produced by code in this repository on the development machine
(Python 3.15.0, NumPy 2.5.5, SciPy 1.18.1). All data are synthetic, generated from known
functions with fixed seeds. Nothing here describes a real material.

## 1. Exact and analytical checks (`tests/scientific/test_predictive.py`, 20 tests)

| Check | Reference | Result |
|---|---|---|
| OLS prediction interval, simple regression | textbook formula `t·s·sqrt(1 + 1/n + (x0−x̄)²/Sxx)` | equal to relative 1e-10 |
| OLS coefficients, 2 inputs, n = 200 | generating coefficients | recovered; residual sd within 15 % of 0.5 |
| Quadratic model on an exact quadratic surface | generating surface | equal to 1e-9 |
| OLS 95 % interval coverage, 600 repeated experiments (n = 20) | 0.95 | inside 0.919–0.981 (±3.5 binomial sd) |
| GP marginal-likelihood gradient | finite differences (`scipy.optimize.check_grad`) | error < 1e-4 |
| GP on `sin(x)` + noise sd 0.1, n = 50 | true function and noise level | RMSE to truth < 0.06; noise sd within 40 % |
| GP 95 % interval on 200 fresh noisy points | 0.95 | inside 0.90–0.99 |
| GP on noise-free data | interpolation; reverts to data mean far away | holds |
| Invariance to the unit of an input (mm vs m) | identical predictions | relative 1e-6 |
| MAE, MSE, RMSE, R², relative error | hand-computed values | equal |
| Held-out RMSE through the API | independent NumPy least squares on the same split | equal to 1e-9 |

## 2. Simulation study of the whole procedure (`scripts/evaluate_predictive.py`)

100 datasets of 40 rows per scenario (30 to fit and choose, 10 held out).

| Scenario | Correct model chosen | Mean observed coverage of the 95 % interval | Median skill vs baseline |
|---|---|---|---|
| Pure noise (no relation) | mean baseline: 92/100 (linear 6, quadratic 1, GP 1) | 0.927 | 0.000 |
| Linear, 2 inputs, noise sd 0.5 | linear: 96/100 (quadratic 3, GP 1) | 0.940 | 0.921 |
| `sin(2x)`, noise sd 0.1 | Gaussian process: 100/100 | 0.943 | 0.844 |

Reading these honestly:

- On data with no relation, the procedure still picks a non-baseline model about 8 times
  in 100. The report then usually shows no skill on the held-out rows and says so.
- Observed coverage is 1–2 points **below** nominal. Model choice and, for the GP,
  hyperparameter estimation are not reflected in the interval. With 10 held-out rows a
  single dataset's coverage can only be a multiple of 0.1.

## 3. Not verified

- **No experimental data.** No claim is made about accuracy on real hydrogels, bioinks
  or printing processes. This needs authorised datasets and review by domain researchers.
- Behaviour with non-normal, heteroscedastic or correlated errors, outliers, repeated
  measurements, batches or time ordering. The method assumes independent rows.
- More than 2 inputs in the simulation study; inputs on very different sampling designs.
- The extrapolation label is geometric (ranges and Mahalanobis distance). It does not
  detect holes inside the cloud of points, and "inside the data" is not a guarantee of
  accuracy.
- Calibration beyond the four coverage levels reported per run.
