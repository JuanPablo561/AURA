"""How far each kind of split is from the error that matters, on SYNTHETIC data.

For every replicate a table is drawn from a known process, the engine is run with a
random split and with the split that matches the process, and the held-out RMSE each
one reports is divided by the RMSE of the final model on a large fresh sample of what
it will really be asked to predict (new batches, or the next period). 1.0 is an honest
estimate; below 1 is optimistic.

Scenarios (one input, y = 2 + 1.5 x + ...):
  batches      30 batches of 4 replicates at one condition each; batch offset sd 1.0,
               replicate scatter sd 0.1. Target: rows of new batches.
  no_batches   120 independent rows labelled in arbitrary groups of 4. Target: new rows.
  drift        80 rows in time order with a drift of 0.05 per row. Target: the next 20.
  no_drift     80 rows in time order without drift. Target: the next 20.

Usage:  python scripts/evaluate_splits.py [replicates]
"""

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.engines.predictive.engine import fit_and_predict  # noqa: E402

SEED = 20261203
Rng = np.random.Generator


def line(x: np.ndarray) -> np.ndarray:
    return np.asarray(2 + 1.5 * x)


def batches(rng: Rng, n_groups: int, offset_sd: float) -> tuple[np.ndarray, np.ndarray]:
    x = np.repeat(rng.uniform(5, 15, n_groups), 4)
    offset = np.repeat(rng.normal(0, offset_sd, n_groups), 4)
    return x, line(x) + offset + rng.normal(0, 0.1, x.size)


def independent(rng: Rng, n: int) -> tuple[np.ndarray, np.ndarray]:
    x = rng.uniform(5, 15, n)
    return x, line(x) + rng.normal(0, 0.5, n)


def drifting(rng: Rng, when: np.ndarray, slope: float) -> tuple[np.ndarray, np.ndarray]:
    x = rng.uniform(5, 15, when.size)
    return x, line(x) + slope * when + rng.normal(0, 0.2, when.size)


def run(x: np.ndarray, y: np.ndarray, fresh_x: np.ndarray, seed: int, **split: object):
    return fit_and_predict(
        input_names=["x"], input_units=["percent"], inputs=x.reshape(-1, 1).tolist(),
        output_name="y", output_unit="kPa", outputs=y.tolist(), is_synthetic=True,
        seed=seed, query_points=fresh_x.reshape(-1, 1).tolist(), **split,  # type: ignore[arg-type]
    )


def scenario(
    name: str, replicates: int, rng: Rng,
    draw: Callable[[Rng], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict]],
) -> None:
    ratios: dict[str, list[float]] = {"random": [], "matched": []}
    covered: dict[str, list[float]] = {"random": [], "matched": []}
    replicated = 0
    for r in range(replicates):
        x, y, fresh_x, fresh_y, split = draw(rng)
        for label, options in (("random", {}), ("matched", split)):
            report = run(x, y, fresh_x, SEED + r, **options)
            predicted = np.array([p.value for p in report.predictions])
            lower = np.array([p.interval_lower for p in report.predictions])
            upper = np.array([p.interval_upper for p in report.predictions])
            truth = float(np.sqrt(np.mean((predicted - fresh_y) ** 2)))
            ratios[label].append(report.test_metrics.rmse / truth)
            covered[label].append(float(np.mean((lower <= fresh_y) & (fresh_y <= upper))))
            if label == "random" and report.data.split.test_rows_with_replicate_in_train:
                replicated += 1
    print(f"\n{name}  ({replicates} replicates)")
    for label in ("random", "matched"):
        q1, median, q3 = np.percentile(ratios[label], [25, 50, 75])
        print(f"  {label:8s} reported RMSE / real RMSE: median {median:.2f} "
              f"(quartiles {q1:.2f}-{q3:.2f}); "
              f"95 % intervals covered {np.mean(covered[label]):.3f} of the real targets")
    print(f"  replicate warning raised on the random split: {replicated} of {replicates}")


def main() -> int:
    replicates = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    rng = np.random.default_rng(SEED)
    labels = [f"g{i // 4}" for i in range(120)]

    def with_batches(rng: Rng):
        x, y = batches(rng, 30, 1.0)
        fresh_x, fresh_y = batches(rng, 500, 1.0)
        return x, y, fresh_x, fresh_y, {"groups": labels}

    def without_batches(rng: Rng):
        x, y = independent(rng, 120)
        fresh_x, fresh_y = independent(rng, 2000)
        return x, y, fresh_x, fresh_y, {"groups": labels}

    def timed(slope: float):
        def draw(rng: Rng):
            x, y = drifting(rng, np.arange(80.0), slope)
            fresh_x, fresh_y = drifting(rng, rng.uniform(80, 100, 2000), slope)
            return x, y, fresh_x, fresh_y, {"order": list(range(80))}
        return draw

    print("SYNTHETIC data. 'matched' is the grouped split for the batch scenarios and the "
          "time-ordered split for the drift scenarios.")
    scenario("batches", replicates, rng, with_batches)
    scenario("no_batches", replicates, rng, without_batches)
    scenario("drift", replicates, rng, timed(0.05))
    scenario("no_drift", replicates, rng, timed(0.0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
