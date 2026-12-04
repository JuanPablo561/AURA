# Monitoring — measured error rates of the drift tests and the interval factor

**All data here are SYNTHETIC** scaled errors (error / interval half-width) drawn from
known processes. No model is fitted: this measures the monitoring rules themselves, not
the predictive engine, and it is not experimental validation.

Run on 2026-12-03 (Windows 11, Python 3.15.0), seed 20261203, 2000 series per cell:

```powershell
python scripts\evaluate_monitoring.py 2000
```

## Drift: share of series flagged

"Honest" scaled errors are normal with sd 1/1.96 (95 % intervals exactly right).

| Process | n = 12 | n = 24 | n = 48 |
|---|---|---|---|
| Stable (false alarms; nominal 0.05) | 0.032 | 0.045 | 0.056 |
| Noise grows linearly from x1 to x3 | 0.199 | 0.352 | 0.606 |
| Bias jumps by half an interval half-width at the midpoint | 0.203 | 0.459 | 0.861 |
| Bias jumps by a tenth of an interval half-width at the midpoint | 0.036 | 0.049 | 0.081 |

Reading: false alarms stay near the nominal 5 %. **Detection is weak**: at the minimum
of 12 observations four of five real drifts of these sizes are missed, and a small bias
shift is practically invisible at every size tested. "No drift detected" must not be
read as "no drift".

## Interval factor: intervals 1.5 times too narrow (honest factor 1.5)

| n | Factor, median (5-95 %) | A new observation inside the rescaled interval (target 0.95) |
|---|---|---|
| 19 | 1.62 (1.15-2.30) | 0.937 |
| 40 | 1.55 (1.22-1.98) | 0.948 |
| 100 | 1.52 (1.31-1.78) | 0.947 |

The 0.937 at n = 19 is sampling error of this run (standard error about 0.005): the
theoretical value is 19/20 = 0.95, and a separate check with 20 000 series (seed 99)
gave 0.9506. The factor itself is noisy with few observations: at n = 19 it ranged
from 1.15 to 2.30 for a true 1.5.

## Limits

- Coverage is guaranteed on average over datasets, and only if future errors are
  exchangeable with past ones. Observations are taken where a researcher chose to
  predict, and processes drift, so this assumption is often false in practice.
- Normal errors only; one size of miscalibration; abrupt and linear drifts only.
  Seasonal or intermittent changes were not tested.
- Time order is the `observed_at` supplied by the user.
- Applying the factor is a separate, owner-approved step (5.2b). The coverage figures
  above are what that step can be expected to deliver, under the same assumptions.
