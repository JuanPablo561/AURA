# Synthetic hydrogel regression case

This offline case uses the project API to store a labelled synthetic dataset, compare
regression models, evaluate the selected model on held-out groups, freeze predictions
and assess them against later simulated observations. It uses an in-memory workspace and
a temporary audit file.

From the SIS directory, with the dependencies from `pyproject.toml` installed, run
`python scripts/run_synthetic_hydrogel.py`. The script prints a JSON report with the
dataset hash, model candidates, split, metrics, extrapolation label and observations
assessment. Run `python -m pytest tests/scientific/test_synthetic_hydrogel_case.py` for
the regression check.

## Data and split

The 64 rows model an elastic modulus in kPa from two arbitrary dimensionless descriptors,
network index $x$ and swelling index $s$. The generating mean is
$4 + 18x^2 + 3(1-s) + 2xs$. This is a test function chosen to exercise curvature and
interaction, with a Gaussian shift of 0.25 kPa standard deviation shared by each group
and independent row noise of 0.35 kPa standard deviation. Eight synthetic groups each
contain four input pairs, with two replicates per pair. The dataset and the split use
seed `20261204`.

Model selection uses grouped cross-validation on 48 rows in six groups. The API measures
held-out error on the 16 rows of two whole unseen groups, with zero exact replicates on
both sides of the split. After refitting on all 64 rows, the API freezes predictions for
16 new points generated with seed `20261205`. The script then generates each point's
comparison value with a fresh shift and independent noise. It sends observations in Pa
and the API reports error in kPa. An extra unobserved point probes extrapolation.

## Observed results

| Check | Result |
| --- | --- |
| Cross-validation RMSE in kPa | Mean baseline 6.823, linear 1.780, quadratic 0.369, Gaussian process 0.444 |
| Selected model | Quadratic |
| Holdout on two synthetic groups | RMSE 0.292 kPa, baseline RMSE 5.105 kPa, MAE 0.255 kPa, R² 0.997 |
| Nominal 95% interval coverage on the holdout | 16 of 16 |
| Comparison against later synthetic observations | RMSE 0.470 kPa, nominal 95% coverage 12 of 16 |
| Post-freeze checks | Extrapolation flagged, frozen prediction integrity verified, all 16 observations synthetic |

The API flags possible recalibration after the comparison against later synthetic
observations. Coverage in 16 rows from two groups can vary substantially with the draw.
The intervals model row-level scatter and omit model-form uncertainty and a separate
estimate of between-group variation. The generating function, descriptors and outcomes
are synthetic. The case establishes software and numerical behavior; validation on
physical materials remains open.
