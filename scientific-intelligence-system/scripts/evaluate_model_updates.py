"""How often does the candidate verdict of the controlled model update get it right?

SYNTHETIC data only: the generating process is known, which is what makes "right"
checkable. Three situations, REPLICATES datasets each, 30 stored rows, 0.2 kPa noise:

  novel         new observations in a region the stored data do not cover, where the
                true curve bends (the update should help);
  same_process  new observations from the same region and process (the model has
                nothing to learn; the update must not be blocked);
  contaminated  new "observations" that are noise unrelated to the process (the update
                must be blocked).

Usage:  python scripts/evaluate_model_updates.py [replicates]
"""

import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.services import experiments, model_updates  # noqa: E402

SEED = 20261203
N_NEW = 8


def truth(c: float) -> float:
    return 2.0 + 1.5 * c + 0.4 * max(c - 9.0, 0.0) ** 2


def one(scenario: str, rng: np.random.Generator) -> model_updates.UpdateComparison:
    c = rng.uniform(5, 9, 30)
    y = [truth(v) + e for v, e in zip(c, rng.normal(0, 0.2, 30), strict=True)]
    dataset, columns = experiments.build_dataset(
        project_id="0" * 32, name="synthetic", inputs=[("concentration", "percent", c.tolist())],
        output=("stiffness", "kPa", y), is_synthetic=True, license=None, created_by="study",
    )
    points = rng.uniform(9.5, 15, N_NEW) if scenario == "novel" else rng.uniform(5, 9, N_NEW)
    run = experiments.predict_from_dataset(
        dataset, columns, query_points=[{"concentration": float(p)} for p in points],
        models=None, test_fraction=0.25, interval_level=0.95, seed=SEED, question="",
        created_by="study",
    )
    results = []
    for prediction in run.predictions:
        value = truth(prediction.inputs["concentration"].value) + rng.normal(0, 0.2)
        if scenario == "contaminated":
            value = float(rng.uniform(-40, 80))
        results.append(experiments.make_result(
            prediction, value=value, unit="kPa", observed_at=None, authorized_by="study",
        ))
    update = model_updates.propose(
        dataset, columns, active_version=1, active_update=None, predictions=run.predictions,
        results=results, seed=SEED, proposed_by="study",
    )
    return update.comparison


def main() -> int:
    replicates = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    print(f"SYNTHETIC DATA. {replicates} datasets per situation, {N_NEW} new observations "
          f"each, seed {SEED}.")
    for scenario in ("novel", "same_process", "contaminated"):
        rng = np.random.default_rng([SEED, len(scenario)])
        comparisons = [one(scenario, rng) for _ in range(replicates)]
        verdicts = Counter(c.verdict.value for c in comparisons)
        ratio = float(np.median([c.candidate_rmse / c.current_rmse for c in comparisons]))
        print(f"{scenario:13s} verdicts={dict(sorted(verdicts.items()))} "
              f"median held-out RMSE ratio candidate/current={ratio:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
