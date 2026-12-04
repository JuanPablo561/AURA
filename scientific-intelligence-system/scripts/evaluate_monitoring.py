"""Error rates of the drift tests and coverage of the advisory interval factor.

SYNTHETIC scaled errors only (error / interval half-width), drawn from known processes.
No model is fitted here: this measures the monitoring rules, not the predictive engine.

Usage:  python scripts/evaluate_monitoring.py [replicates]
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.services import monitoring  # noqa: E402
from sis.services.experiments import Comparison  # noqa: E402

SEED = 20261203
START = datetime(2026, 1, 1, tzinfo=UTC)
HONEST = 1 / 1.96  # sd of scaled errors when 95 % normal intervals are exactly right


def series(scaled: np.ndarray) -> list[tuple[datetime, Comparison]]:
    return [
        (START + timedelta(days=i), Comparison(
            prediction_id=f"{i:032x}", variable="y", unit="kPa", predicted=0.0,
            observed=-float(u), error=float(u), relative_error=None, interval_lower=-1.0,
            interval_upper=1.0, interval_level=0.95, inside_interval=abs(u) <= 1,
            retrospective=False,
        ))
        for i, u in enumerate(scaled)
    ]


def main() -> int:
    replicates = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    rng = np.random.default_rng(SEED)
    print(f"SYNTHETIC DATA. {replicates} series per cell, seed {SEED}.")

    print("\nDrift: share of series flagged")
    processes = {
        "stable (false alarms)": lambda n: rng.normal(0, HONEST, n),
        "noise grows x1 -> x3": lambda n: rng.normal(0, HONEST, n) * np.linspace(1, 3, n),
        "bias jumps by half an interval at midpoint":
            lambda n: rng.normal(0, HONEST, n) + np.where(np.arange(n) >= n // 2, 0.5, 0.0),
        "bias jumps by a tenth of an interval at midpoint":
            lambda n: rng.normal(0, HONEST, n) + np.where(np.arange(n) >= n // 2, 0.1, 0.0),
    }
    for name, draw in processes.items():
        cells = []
        for n in (12, 24, 48):
            flagged = np.mean([
                monitoring.drift(series(draw(n))).drift_suspected for _ in range(replicates)
            ])
            cells.append(f"n={n}: {flagged:.3f}")
        print(f"  {name:50s} " + "  ".join(cells))

    print("\nCalibration factor: intervals 1.5x too narrow (honest factor 1.5)")
    for n in (19, 40, 100):
        factors, covered = [], []
        for _ in range(replicates):
            report = monitoring.calibration(
                series(rng.normal(0, 1.5 * HONEST, n)), drift_suspected=False
            )
            assert report.factor is not None
            factors.append(report.factor)
            covered.append(abs(rng.normal(0, 1.5 * HONEST)) <= report.factor)
        low, median, high = np.percentile(factors, [5, 50, 95])
        print(f"  n={n:3d}: factor median {median:.2f} (5-95 %: {low:.2f}-{high:.2f}); "
              f"a new observation inside the rescaled interval: {np.mean(covered):.3f} "
              "(target 0.95)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
