"""Simulation study of the predictive engine on SYNTHETIC data with known answers.

For each scenario, 100 datasets of 40 rows are drawn from a known generating function and
passed through the whole procedure (hold-out, cross-validated choice, test evaluation).
Reported: which model was chosen, the observed coverage of the 95 % interval on the
held-out rows, and the skill against the mean baseline.

This measures whether the procedure behaves correctly when the truth is known. It says
nothing about any real material. Results: docs/evaluation/PREDICTIVE_VALIDATION.md

Run:  python scripts/evaluate_predictive.py
"""

import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sis.engines.predictive.engine import fit_and_predict  # noqa: E402

RUNS = 100
ROWS = 40
Generator = Callable[[np.random.Generator], tuple[np.ndarray, np.ndarray]]


def _noise(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    return rng.uniform(0, 1, (ROWS, 2)), rng.normal(10, 1, ROWS)


def _linear(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    x = rng.uniform(0, 10, (ROWS, 2))
    return x, 5 + 2 * x[:, 0] - x[:, 1] + rng.normal(0, 0.5, ROWS)


def _sine(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    x = rng.uniform(0, 6, (ROWS, 1))
    return x, np.sin(2 * x[:, 0]) + rng.normal(0, 0.1, ROWS)


SCENARIOS: dict[str, tuple[Generator, str]] = {
    "pure noise (output independent of inputs)": (_noise, "mean_baseline"),
    "linear, 2 inputs, noise sd 0.5": (_linear, "linear"),
    "sin(2x), noise sd 0.1": (_sine, "gaussian_process"),
}


def main() -> None:
    for label, (generate, expected) in SCENARIOS.items():
        chosen: Counter[str] = Counter()
        coverage, skill = [], []
        for run in range(RUNS):
            x, y = generate(np.random.default_rng(1000 + run))
            report = fit_and_predict(
                input_names=[f"x{j + 1}" for j in range(x.shape[1])],
                input_units=["dimensionless"] * x.shape[1], inputs=x.tolist(),
                output_name="y", output_unit="dimensionless", outputs=y.tolist(),
                seed=run, is_synthetic=True,
            )
            chosen[report.selected_model] += 1
            coverage.append(report.test_metrics.interval_coverage)
            skill.append(report.test_metrics.skill_vs_baseline)
        print(f"{label}\n  expected model: {expected}; chosen: {dict(chosen.most_common())}")
        print(f"  mean observed coverage of the 95% interval on held-out rows: "
              f"{np.mean(coverage):.3f}")
        print(f"  median skill vs mean baseline: {np.median(skill):.3f}")


if __name__ == "__main__":
    main()
