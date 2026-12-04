# ADR-0008: A model version is a data version; updates are proposed, judged, approved

Date: 2026-12-03 · Status: accepted

## Context

Task 5.1 asks for learning from experimental results under control: candidate, comparison
with the current model, human approval, versioning and rollback. The predictive engine
(ADR-0007) keeps no fitted model: it refits from a table and a seed on every run, and the
result is reproducible from those two things.

## Decision

1. **A model version is the data it is fitted to.** Version 1 is the stored dataset.
   An approved update adds observation rows (inputs of a frozen prediction, observed
   output converted to the dataset's unit). Only the list of observation ids and a
   content hash are stored; the hash is recomputed whenever the version is used and a
   mismatch refuses the prediction. No serialised model, so nothing can drift from its
   data.
2. **Which observations count**: recorded against an intact prediction of this dataset
   and dated after it was frozen. The user can exclude observations by id.
3. **Judging a candidate** uses only observations not in the active version. The current
   model never saw them; the candidate predicts each from a fit that left its fold out
   (up to 5 folds, seeded). Reported: RMSE, MAE, interval coverage of both, and a
   one-sided Wilcoxon signed-rank test on paired absolute errors.
4. **Blocks on approval**: (a) the paired test says the candidate is worse (p < 0.05);
   (b) refitted with the new rows, the candidate fits the rows shared with the current
   version more than 2 times worse (in-sample RMSE); (c) the active version changed
   since the candidate was evaluated. At least 5 new observations are required.
5. **Authority**: any project member may propose; only the owner decides and rolls back,
   always with a written reason that passes the safety screen. Everything is audited.
6. **History** is an append-only list of activations; rollback appends, never deletes.
   Version numbers are never reused. One undecided candidate per dataset.

## Alternatives rejected

- *Block whenever candidate RMSE is higher*: once a model has converged the two RMSEs
  differ by noise, so about half of all legitimate updates would be blocked.
- *Paired test alone*: with 5-10 observations it cannot detect a harmful candidate when
  the new observations are garbage (both models miss them); found by a failing test,
  hence guard (b).
- *Store pickled models*: unsafe to load, and can disagree with the data they claim.
- *Automatic updates*: forbidden by the project rules (human supervision).

## Consequences and limits

- Guard (b)'s factor 2 is a judgement, not derived; it is in-sample, so a flexible model
  can absorb moderate contamination without tripping it. Measured behaviour on synthetic
  data is in `docs/evaluation/MODEL_UPDATE_VALIDATION.md`.
- New observations are taken where a researcher chose to predict, not at random: the
  comparison describes those points only.
- Proposer and approver may be the same person. No drift detection, no recalibration of
  intervals without refitting. Rows are assumed independent (ADR-0007).
