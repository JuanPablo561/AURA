"""Rules of the controlled model update that do not need the API. SYNTHETIC data."""

from datetime import timedelta

import numpy as np
import pytest

from sis.contracts import ExperimentalDataset, ModelUpdate, ModelUpdateStatus, Prediction
from sis.services import experiments, model_updates

SEED = 20261203
Columns = dict[str, list[float]]


def _dataset() -> tuple[ExperimentalDataset, Columns]:
    rng = np.random.default_rng(SEED)
    x = rng.uniform(0, 10, 24)
    y = 1.0 + 2.0 * x + rng.normal(0, 0.1, 24)
    return experiments.build_dataset(
        project_id="0" * 32, name="line", inputs=[("x", "mm", x.tolist())],
        output=("y", "kPa", y.tolist()), is_synthetic=True, license=None, created_by="t",
    )


def _predictions(dataset: ExperimentalDataset, columns: Columns, n: int) -> list[Prediction]:
    return experiments.predict_from_dataset(
        dataset, columns, query_points=[{"x": float(v)} for v in np.linspace(1, 9, n)],
        models=None, test_fraction=0.25, interval_level=0.95, seed=SEED, question="",
        created_by="t",
    ).predictions


def test_only_observations_that_can_test_a_prediction_become_rows() -> None:
    dataset, columns = _dataset()
    first, second, third, fourth = _predictions(dataset, columns, 4)
    good = experiments.make_result(first, value=3000.0, unit="Pa", observed_at=None,
                                   authorized_by="t")
    assert first.frozen_at is not None
    early = experiments.make_result(
        second, value=5.0, unit="kPa", observed_at=first.frozen_at - timedelta(days=1),
        authorized_by="t",
    )
    altered = third.model_copy(update={"question": "changed after freezing"})
    on_altered = experiments.make_result(third, value=5.0, unit="kPa", observed_at=None,
                                         authorized_by="t")
    foreign = fourth.model_copy(update={
        "dataset_ids": ["f" * 32], "frozen_at": None, "frozen_sha256": None,
    }).freeze()  # intact, but made from another dataset
    on_foreign = experiments.make_result(fourth, value=5.0, unit="kPa", observed_at=None,
                                         authorized_by="t")

    rows = model_updates.observation_rows(
        dataset, [first, second, altered, foreign], [good, early, on_altered, on_foreign]
    )
    assert list(rows) == [good.id]
    x, y = rows[good.id]
    assert x == [first.inputs["x"].value] and y == pytest.approx(3.0)  # Pa -> kPa


def test_version_one_hash_is_the_dataset_hash_and_rows_change_it() -> None:
    dataset, columns = _dataset()
    assert model_updates.training_hash(dataset, columns, []) == dataset.content_sha256
    one = model_updates.training_hash(dataset, columns, [([1.0], 3.0)])
    assert one != dataset.content_sha256
    assert one != model_updates.training_hash(dataset, columns, [([1.0], 3.1)])


def _candidate(n: int = 6) -> tuple[ExperimentalDataset, Columns, ModelUpdate, dict]:  # type: ignore[type-arg]
    dataset, columns = _dataset()
    predictions = _predictions(dataset, columns, n)
    rng = np.random.default_rng(3)
    results = [
        experiments.make_result(p, value=1.0 + 2.0 * p.inputs["x"].value + rng.normal(0, 0.1),
                                unit="kPa", observed_at=None, authorized_by="t")
        for p in predictions
    ]
    update = model_updates.propose(
        dataset, columns, active_version=1, active_update=None, predictions=predictions,
        results=results, seed=SEED, proposed_by="t",
    )
    return dataset, columns, update, model_updates.observation_rows(
        dataset, predictions, results
    )


def test_proposal_is_reproducible_and_refused_below_the_minimum() -> None:
    dataset, columns = _dataset()
    predictions = _predictions(dataset, columns, 4)
    results = [experiments.make_result(p, value=5.0, unit="kPa", observed_at=None,
                                       authorized_by="t") for p in predictions]
    with pytest.raises(model_updates.UpdateRefusedError) as refused:
        model_updates.propose(
            dataset, columns, active_version=1, active_update=None,
            predictions=predictions, results=results, seed=SEED, proposed_by="t",
        )
    assert refused.value.reason == "insufficient_observations"

    _, _, first, _ = _candidate()
    _, _, second, _ = _candidate()
    assert first.comparison == second.comparison
    assert first.training_sha256 == second.training_sha256
    assert first.comparison.n_held_out == 6 and first.comparison.folds == 5
    assert first.n_rows_after == first.n_rows_before + 6
    # Same process, nothing to learn: must not be reported as an improvement or blocked.
    assert first.comparison.verdict.value == "no_clear_difference"


def test_decision_rules() -> None:
    _, _, update, _ = _candidate()
    decide = model_updates.decide
    rejected, none = decide(update, approve=False, reason="not now", decided_by="o",
                            active_version=1, next_version=2)
    assert rejected.status is ModelUpdateStatus.REJECTED and none is None
    assert rejected.model_version is None and rejected.decided_by == "o"

    approved, activation = decide(update, approve=True, reason="checked", decided_by="o",
                                  active_version=1, next_version=2)
    assert approved.status is ModelUpdateStatus.APPROVED and approved.model_version == 2
    assert activation is not None and activation.update_id == update.id
    assert activation.model_version == 2 and activation.kind.value == "approval"
    assert update.status is ModelUpdateStatus.CANDIDATE  # the input is not mutated

    for decided in (rejected, approved):
        with pytest.raises(model_updates.UpdateRefusedError) as again:
            decide(decided, approve=True, reason="again", decided_by="o", active_version=1,
                   next_version=3)
        assert again.value.reason == "already_decided"
    with pytest.raises(model_updates.UpdateRefusedError) as stale:
        decide(update, approve=True, reason="late", decided_by="o", active_version=2,
               next_version=3)
    assert stale.value.reason == "stale"


def test_an_approved_version_is_rechecked_against_its_hash() -> None:
    dataset, columns, update, rows = _candidate()
    approved, _ = model_updates.decide(update, approve=True, reason="checked", decided_by="o",
                                       active_version=1, next_version=2)
    assert len(model_updates.version_rows(dataset, columns, approved, rows)) == 6
    assert model_updates.version_rows(dataset, columns, None, rows) == []

    changed = dict(rows)
    first = approved.result_ids[0]
    changed[first] = (changed[first][0], changed[first][1] + 1.0)
    with pytest.raises(model_updates.TrainingDataChangedError, match="approved hash"):
        model_updates.version_rows(dataset, columns, approved, changed)
    del changed[first]
    with pytest.raises(model_updates.TrainingDataChangedError, match="missing"):
        model_updates.version_rows(dataset, columns, approved, changed)
