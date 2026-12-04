# Controlled model update — measured behaviour of the candidate verdict

**All data here are SYNTHETIC.** The generating process is known, which is the only
reason a verdict can be called right or wrong. Nothing below is experimental validation.

Run on 2026-12-03 (Windows 11, Python 3.15.0), engine 0.1.0, seed 20261203:

```powershell
python scripts\evaluate_model_updates.py 60
```

Setup: 30 stored rows of `stiffness = 2 + 1.5 c + 0.4 max(c - 9, 0)^2` with 0.2 kPa
Gaussian noise, `c` uniform in 5-9 %; 8 new observations per dataset; 60 datasets per
situation. Rules under test are those of ADR-0008.

| Situation | improvement_supported | no_clear_difference | candidate_worse (blocked) | Median held-out RMSE, candidate / current |
|---|---|---|---|---|
| **novel**: new observations at 9.5-15 %, where the curve bends | 56 | 1 | 3 | 0.071 |
| **same_process**: new observations at 5-9 %, same process | 7 | 47 | 6 | 0.997 |
| **contaminated**: new values are uniform noise in -40..80 kPa | 0 | 0 | 60 | 1.007 |

## What this shows

- Gross contamination was blocked in 60 of 60 datasets. Note the held-out RMSE ratio
  (1.007): the paired comparison alone could not have seen it, because both models miss
  garbage equally. The block came from the retained-data guard.
- A useful update was recognised in 56 of 60 datasets; the candidate's held-out error was
  typically 14 times smaller.

## What is wrong with it

- **Legitimate updates are sometimes blocked**: 3 of 60 (novel) and 6 of 60
  (same_process). The owner's only recourse is to reject, gather more observations or
  exclude some, and propose again. The cause was not investigated per case; candidates
  are the paired test firing by chance (nominal 5 %) and the retained-data guard when
  model selection changes family.
- **"improvement_supported" appeared in 7 of 60 same-process datasets** (12 %), above
  the nominal 5 % of the test. More data can give a small real gain, so not all of
  these are false; the label still overstates what 8 observations show. It never
  authorises anything by itself: a human decides.
- 60 datasets per situation: each proportion above carries a sampling error of several
  percentage points.
- One process, one noise level, one input, one number of new observations, one kind of
  contamination (gross). Moderate contamination, biased instruments, and a few bad
  values among good ones were **not** tested and are expected to be harder to detect.
- The guard's factor (2) was chosen by judgement before this run and not tuned on it.

## Not measured

Behaviour on real experimental data; behaviour with correlated or replicated rows;
power as a function of the number of new observations.
