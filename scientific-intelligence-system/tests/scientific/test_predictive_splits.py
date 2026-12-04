"""Grouped and time-ordered splits, and the check for replicates on both sides of a split.

All data here are SYNTHETIC, generated from known functions with a fixed seed.
"""

from typing import Any

import numpy as np
import pytest

from sis.engines.predictive.engine import (
    MIN_GROUPS,
    InsufficientDataError,
    PredictiveInputError,
    SplitKind,
    fit_and_predict,
    split_rows,
)

SEED = 20261203


def _run(x: np.ndarray, y: np.ndarray, **kwargs: Any) -> Any:
    return fit_and_predict(
        input_names=["x"], input_units=["percent"], inputs=x.reshape(-1, 1).tolist(),
        output_name="y", output_unit="kPa", outputs=y.tolist(), is_synthetic=True,
        **{"seed": SEED, **kwargs},
    )


def test_the_random_split_is_the_one_the_engine_always_made() -> None:
    plan = split_rows(40, SEED, 0.25)
    order = np.random.default_rng(SEED).permutation(40)
    assert plan.kind is SplitKind.RANDOM
    assert plan.test.tolist() == order[:10].tolist()
    assert plan.train.tolist() == order[10:].tolist()
    held = np.concatenate([fold[1] for fold in plan.folds])
    assert sorted(held.tolist()) == list(range(30)) and len(plan.folds) == 5
    for fit, out in plan.folds:
        assert not set(fit.tolist()) & set(out.tolist())


def test_a_grouped_split_never_puts_one_group_on_both_sides() -> None:
    groups = [f"batch-{i // 4}" for i in range(48)]  # 12 groups of 4 rows
    plan = split_rows(48, SEED, 0.25, groups=groups)
    assert plan.kind is SplitKind.GROUPED and plan.n_groups == 12

    def of(rows: np.ndarray) -> set[str]:
        return {groups[i] for i in rows.tolist()}

    assert not of(plan.train) & of(plan.test)
    assert plan.test.size >= 12 and plan.n_test_groups == len(of(plan.test)) == 3
    assert sorted([*plan.train.tolist(), *plan.test.tolist()]) == list(range(48))
    assert len(plan.folds) == 5
    for fit, out in plan.folds:  # indices into the training rows
        assert not of(plan.train[fit]) & of(plan.train[out])
    held = np.concatenate([fold[1] for fold in plan.folds])
    assert sorted(held.tolist()) == list(range(plan.train.size))

    again = split_rows(48, SEED, 0.25, groups=groups)
    assert again.test.tolist() == plan.test.tolist()
    assert split_rows(48, SEED + 1, 0.25, groups=groups).test.tolist() != plan.test.tolist()


def test_grouped_split_copes_with_groups_of_unequal_size() -> None:
    groups = ["big"] * 20 + [f"g{i}" for i in range(20)]
    plan = split_rows(40, SEED, 0.25, groups=groups)
    assert plan.test.size >= 10
    assert not {groups[i] for i in plan.train} & {groups[i] for i in plan.test}


def test_too_few_groups_and_malformed_requests_are_refused() -> None:
    with pytest.raises(InsufficientDataError, match=f"at least {MIN_GROUPS}"):
        split_rows(40, SEED, 0.25, groups=[f"g{i % 4}" for i in range(40)])
    with pytest.raises(PredictiveInputError, match="one group label per row"):
        split_rows(40, SEED, 0.25, groups=["a"] * 39)
    with pytest.raises(PredictiveInputError, match="one time value per row"):
        split_rows(40, SEED, 0.25, order=[1.0] * 39)
    with pytest.raises(PredictiveInputError, match="finite"):
        split_rows(40, SEED, 0.25, order=[float("nan")] * 40)
    with pytest.raises(PredictiveInputError, match="not both"):
        split_rows(40, SEED, 0.25, groups=["a"] * 40, order=[1.0] * 40)
    with pytest.raises(InsufficientDataError, match="same time"):
        split_rows(40, SEED, 0.25, order=[3.0] * 40)


def test_a_time_ordered_split_tests_on_the_latest_rows_and_never_fits_on_the_future() -> None:
    rng = np.random.default_rng(SEED)
    when = rng.permutation(40).astype(float)  # rows are not listed in time order
    plan = split_rows(40, SEED, 0.25, order=when.tolist())
    assert plan.kind is SplitKind.TIME_ORDERED
    assert sorted(when[plan.test].tolist()) == [float(t) for t in range(30, 40)]
    assert when[plan.train].max() < when[plan.test].min()
    assert len(plan.folds) == 4
    for fit, out in plan.folds:
        assert when[plan.train[fit]].max() < when[plan.train[out]].min()
    # The first half of the training rows is only ever fitted on, never scored.
    held = np.concatenate([fold[1] for fold in plan.folds])
    assert sorted(when[plan.train[held]].tolist()) == [float(t) for t in range(15, 30)]


def test_rows_measured_at_the_same_time_stay_on_the_same_side() -> None:
    when = [float(i // 4) for i in range(40)]  # ten sessions of four rows
    plan = split_rows(40, SEED, 0.25, order=when)  # target 10 rows -> 3 whole sessions
    assert {when[i] for i in plan.test} == {7.0, 8.0, 9.0} and plan.test.size == 12
    assert {when[i] for i in plan.train} == {float(t) for t in range(7)}


def test_replicates_on_both_sides_of_a_random_split_are_reported() -> None:
    rng = np.random.default_rng(SEED)
    conditions = np.repeat(np.linspace(5, 15, 16), 3)  # every condition measured 3 times
    y = 2 + 1.5 * conditions + rng.normal(0, 0.3, conditions.size)
    report = _run(conditions, y)
    split = report.data.split
    assert split.kind is SplitKind.RANDOM and split.replicated_rows == 48
    assert split.test_rows_with_replicate_in_train > 0
    warning = next(w for w in report.warnings if "same input values" in w)
    assert str(split.test_rows_with_replicate_in_train) in warning and "group" in warning

    grouped = _run(conditions, y, groups=[f"c{i // 3}" for i in range(48)])
    assert grouped.data.split.kind is SplitKind.GROUPED
    assert grouped.data.split.test_rows_with_replicate_in_train == 0
    assert not any("same input values" in w for w in grouped.warnings)
    assert grouped.data.n_train + grouped.data.n_test == 48
    assert any("group" in text for text in grouped.limitations)

    distinct = _run(np.linspace(5, 15, 48), y)
    assert distinct.data.split.replicated_rows == 0
    assert not any("same input values" in w for w in distinct.warnings)


def _batches(seed: int, n_groups: int, per_group: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """Each batch is one condition measured several times, with its own offset (sd 1)
    much larger than the replicate scatter (sd 0.1)."""
    rng = np.random.default_rng(seed)
    x = np.repeat(rng.uniform(5, 15, n_groups), per_group)
    offset = np.repeat(rng.normal(0, 1.0, n_groups), per_group)
    return x, 2 + 1.5 * x + offset + rng.normal(0, 0.1, x.size)


def test_with_batch_effects_only_the_grouped_estimate_matches_the_error_on_new_batches() -> None:
    x, y = _batches(SEED, 30)
    groups = [f"batch-{i // 4}" for i in range(x.size)]
    fresh_x, fresh_y = _batches(SEED + 1, 400)
    queries = fresh_x.reshape(-1, 1).tolist()

    def error_on_new_batches(report: Any) -> float:
        predicted = np.array([p.value for p in report.predictions])
        return float(np.sqrt(np.mean((predicted - fresh_y) ** 2)))

    random = _run(x, y, query_points=queries)
    grouped = _run(x, y, groups=groups, query_points=queries)
    truth_random, truth_grouped = error_on_new_batches(random), error_on_new_batches(grouped)

    # The random split scores replicates of batches it has already seen.
    assert random.test_metrics.rmse < 0.5 * truth_random
    assert random.data.split.test_rows_with_replicate_in_train > 0
    # The grouped split scores batches it has never seen, as a new batch would be.
    assert 0.6 * truth_grouped < grouped.test_metrics.rmse < 1.6 * truth_grouped
    assert grouped.test_metrics.rmse > 2 * random.test_metrics.rmse


def test_with_a_drifting_process_the_time_ordered_estimate_is_the_less_optimistic() -> None:
    rng = np.random.default_rng(SEED)
    n = 80
    x = rng.uniform(5, 15, n)
    y = 2 + 1.5 * x + 0.05 * np.arange(n) + rng.normal(0, 0.2, n)  # slow upward drift
    later_x = rng.uniform(5, 15, 400)
    later_y = 2 + 1.5 * later_x + 0.05 * rng.uniform(n, n + 20, 400) + rng.normal(0, 0.2, 400)
    queries = later_x.reshape(-1, 1).tolist()

    random = _run(x, y, query_points=queries)
    ordered = _run(x, y, order=list(range(n)), query_points=queries)
    predicted = np.array([p.value for p in ordered.predictions])
    truth = float(np.sqrt(np.mean((predicted - later_y) ** 2)))

    assert ordered.data.split.kind is SplitKind.TIME_ORDERED
    assert random.test_metrics.rmse < ordered.test_metrics.rmse < truth * 1.2
    assert abs(ordered.test_metrics.rmse - truth) < abs(random.test_metrics.rmse - truth)
    assert any("earlier rows" in text for text in ordered.limitations)
