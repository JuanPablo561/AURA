# Grouped and time-ordered splits: measured behaviour

**All data are synthetic.** Produced by `python scripts/evaluate_splits.py 60`
(seed 20261203, 2026-12-04, engine 0.1.0). Nothing here describes a real material.

## Question

When rows are not independent, how far is the held-out error the engine reports from
the error on what the model will really be asked to predict?

For each of 60 replicates a table is drawn from a known process and the engine is run
twice: with the default random split, and with the split that matches the process
("matched": grouped for batches, time-ordered for drift). The reported held-out RMSE
is divided by the RMSE of the final model on a large fresh sample of the real target.
**1.0 is an honest estimate; below 1 is optimistic.** The last column is the share of
the fresh targets inside the final model's 95 % intervals.

One input, `y = 2 + 1.5 x + ...`:

| Scenario | Process | Real target |
|---|---|---|
| batches | 30 batches, 4 replicates at one condition each; batch offset sd 1.0, replicate scatter sd 0.1 | rows of new batches |
| no_batches | 120 independent rows, labelled in arbitrary groups of 4 | new rows |
| drift | 80 rows in time order, drift of 0.05 per row | the next 20 rows |
| no_drift | 80 rows in time order, no drift | the next 20 rows |

## Results

| Scenario | Split | Reported / real RMSE, median (quartiles) | 95 % interval coverage of real targets |
|---|---|---|---|
| batches | random | 0.73 (0.12–0.91) | 0.865 |
| batches | grouped | 0.94 (0.80–1.09) | 0.927 |
| no_batches | random | 0.97 (0.89–1.09) | 0.949 |
| no_batches | grouped | 1.00 (0.92–1.08) | 0.948 |
| drift | random | 0.46 (0.43–0.50) | 0.354 |
| drift | time-ordered | 0.80 (0.78–0.81) | 0.352 |
| no_drift | random | 0.97 (0.87–1.09) | 0.948 |
| no_drift | time-ordered | 0.97 (0.89–1.11) | 0.948 |

The replicate warning (held-out rows whose inputs also occur in the training rows) was
raised on the random split in 60 of 60 `batches` replicates and in 0 of 60 replicates
of each other scenario.

## What this shows

- **Batches.** The random split is optimistic and erratic: in a quarter of the
  replicates it reported less than 12 % of the real error (a flexible model memorised
  the batches it was then tested on). The grouped split is close to honest.
- **No batches, no drift.** Using a grouped or time-ordered split when it is not needed
  cost nothing measurable here.
- **Drift.** The time-ordered split halves the optimism but is still optimistic (0.80):
  the next period is further from the fitted data than the held-out one was. It
  exposes drift; it does not predict it.

## What this does not show

- **The intervals are not fixed by the split.** With batches, 95 % intervals covered
  0.865 (random) or 0.927 (grouped) of new-batch rows; under drift about 0.35 either
  way. The split changes how the model is *tested and chosen*, not how its intervals
  are built: they model row-level scatter only. The improvement under the grouped
  split comes from a different model being selected, not from a between-group term.
- One input, one effect size per scenario, 60 replicates, normal noise, equal group
  sizes. Other sizes were not explored; the quartiles above are the only measure of
  spread.
- Groups and time order together were not tested: the engine refuses that combination.
- No experimental data. Whether real batches of a real bioink behave like a constant
  offset is not something this study can say.
