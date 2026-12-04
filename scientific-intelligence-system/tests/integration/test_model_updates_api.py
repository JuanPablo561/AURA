"""Controlled model update: candidate, comparison on held-out observations, human
decision, version history and rollback.

Runs against both stores (in-memory and PostgreSQL). All data are SYNTHETIC: the "true"
process is known, which is the only reason improvement can be asserted here.
"""

from pathlib import Path
from typing import Any

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import text

from sis.api.app import create_app
from sis.contracts import Provenance, ResearchProject
from sis.repositories.database import make_engine
from tests.conftest import ADMIN, BOB, CAROL, make_settings

SEED = 20261203
REASON = "Reviewed the twelve new runs; instrument calibrated."


def truth(concentration: float) -> float:
    """Curved: a straight line fitted on 5-9 % is wrong at 12-15 %."""
    return 2.0 + 1.5 * concentration + 0.4 * max(concentration - 9.0, 0.0) ** 2


def _table() -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    concentration = rng.uniform(5, 9, 30)
    stiffness = [truth(c) + e for c, e in zip(concentration, rng.normal(0, 0.2, 30), strict=True)]
    return {
        "name": "stiffness, low concentrations (synthetic)",
        "inputs": [{"name": "concentration", "unit": "percent",
                    "values": concentration.tolist()}],
        "output": {"name": "stiffness", "unit": "kPa", "values": stiffness},
        "is_synthetic": True,
    }


def _setup(client: TestClient, members: list[str] | None = None) -> tuple[str, str]:
    if members:  # the API creates projects without members
        repository = client.app.state.services.repository  # type: ignore[attr-defined]
        project = repository.add_project(ResearchProject(
            name="p", owner_id="bob", member_ids=members,
            provenance=Provenance(source="test", created_by="bob"),
        )).id
    else:
        project = client.post("/api/v1/projects", headers=BOB, json={"name": "p"}).json()["id"]
    dataset = client.post(f"/api/v1/projects/{project}/datasets", headers=BOB, json=_table())
    assert dataset.status_code == 201, dataset.text
    return project, dataset.json()["id"]


def _predict(client: TestClient, project: str, dataset: str, points: list[float]) -> Any:
    response = client.post(
        f"/api/v1/projects/{project}/datasets/{dataset}/predictions", headers=BOB,
        json={"query_points": [{"concentration": c} for c in points]},
    )
    assert response.status_code == 201, response.text
    return response.json()["predictions"]


def _observe_truth(
    client: TestClient, project: str, dataset: str, points: list[float], seed: int = 1
) -> list[str]:
    """Predict at ``points`` and record the (synthetic) true value for each."""
    rng = np.random.default_rng(seed)
    ids = []
    for prediction in _predict(client, project, dataset, points):
        value = truth(prediction["inputs"]["concentration"]["value"]) + rng.normal(0, 0.2)
        response = client.post(
            f"/api/v1/projects/{project}/predictions/{prediction['id']}/observations",
            headers=BOB, json={"value": value, "unit": "kPa"},
        )
        assert response.status_code == 201, response.text
        ids.append(response.json()["result"]["id"])
    return ids


HIGH = [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0, 13.5, 14.0, 14.5, 15.0, 9.5]


def _urls(project: str, dataset: str) -> tuple[str, str]:
    base = f"/api/v1/projects/{project}/datasets/{dataset}"
    return f"{base}/model", f"{base}/model-updates"


def _decide(client: TestClient, project: str, update: str, approve: bool,
            headers: dict[str, str] = BOB, reason: str = REASON) -> Any:
    return client.post(f"/api/v1/projects/{project}/model-updates/{update}/decision",
                       headers=headers, json={"approve": approve, "reason": reason})


def test_a_dataset_starts_at_version_one_and_too_few_observations_are_refused(
    client: TestClient,
) -> None:
    project, dataset = _setup(client)
    state_url, updates_url = _urls(project, dataset)
    state = client.get(state_url, headers=BOB).json()
    assert state["active_version"] == 1 and state["active_update_id"] is None
    assert state["n_training_rows"] == 30 and state["n_new_observations"] == 0
    assert state["updates"] == [] and state["history"] == []

    _observe_truth(client, project, dataset, HIGH[:4])
    assert client.get(state_url, headers=BOB).json()["n_new_observations"] == 4
    refused = client.post(updates_url, headers=BOB, json={})
    assert refused.status_code == 422
    assert refused.json()["detail"]["reason"] == "insufficient_observations"
    assert client.get(state_url, headers=BOB).json()["updates"] == []
    assert client.get(state_url, headers=CAROL).status_code == 404
    assert client.post(updates_url, headers=CAROL, json={}).status_code == 404


def test_candidate_changes_nothing_until_approved_then_predictions_use_it(
    client: TestClient,
) -> None:
    project, dataset = _setup(client)
    state_url, updates_url = _urls(project, dataset)
    before = _predict(client, project, dataset, [14.0])[0]
    assert before["model_version"] == "0.1.0"
    results = _observe_truth(client, project, dataset, HIGH)

    proposed = client.post(updates_url, headers=BOB, json={})
    assert proposed.status_code == 201, proposed.text
    candidate = proposed.json()
    assert candidate["status"] == "candidate" and candidate["model_version"] is None
    assert candidate["base_version"] == 1 and candidate["proposed_by"] == "bob"
    assert candidate["new_result_ids"] == candidate["result_ids"] == results
    assert (candidate["n_rows_before"], candidate["n_rows_after"]) == (30, 42)
    assert candidate["training_sha256"] != candidate["base_training_sha256"]
    assert candidate["provenance"]["is_synthetic"] is True
    comparison = candidate["comparison"]
    assert comparison["n_held_out"] == 12 and comparison["folds"] == 5
    # The straight line misses the curvature it never saw; the candidate has seen
    # neighbouring points of each held-out one.
    assert comparison["candidate_rmse"] < 0.5 * comparison["current_rmse"]
    assert comparison["verdict"] == "improvement_supported" and comparison["p_value"] < 0.05
    # Learning the curvature did not cost the fit of the rows it already had.
    assert comparison["retained_n"] == 30
    assert comparison["retained_rmse_candidate"] < 2 * comparison["retained_rmse_current"]

    # Proposing is not applying.
    assert client.get(state_url, headers=BOB).json()["active_version"] == 1
    unchanged = _predict(client, project, dataset, [14.0])[0]
    assert unchanged["central"] == before["central"]
    assert client.post(updates_url, headers=BOB, json={}).status_code == 409  # one at a time

    approved = _decide(client, project, candidate["id"], True)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "approved" and body["model_version"] == 2
    assert body["decided_by"] == "bob" and body["decision_reason"] == REASON
    assert body["comparison"] == comparison

    state = client.get(state_url, headers=BOB).json()
    assert state["active_version"] == 2 and state["active_update_id"] == candidate["id"]
    assert state["n_training_rows"] == 42 and state["n_new_observations"] == 0
    assert [(h["model_version"], h["kind"]) for h in state["history"]] == [(2, "approval")]

    after = _predict(client, project, dataset, [14.0])[0]
    assert after["model_version"] == "0.1.0+data.v2"
    assert f"training_sha256={candidate['training_sha256']}" in after["constraints"]
    assert "data_version=2" in after["constraints"]
    value_before = before["central"]["stiffness"]["value"]
    value_after = after["central"]["stiffness"]["value"]
    assert abs(value_after - truth(14.0)) < abs(value_before - truth(14.0))
    # A stored prediction is never rewritten by an update.
    stored = client.get(f"/api/v1/projects/{project}/predictions/{before['id']}",
                        headers=BOB).json()
    assert stored["prediction"] == before and stored["intact"] is True

    again = _decide(client, project, candidate["id"], False)
    assert again.status_code == 409 and again.json()["detail"]["reason"] == "already_decided"

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    decision = next(e for e in reversed(events) if e["action"] == "model_update.decide"
                    and e["outcome"] == "success")
    assert decision["details"]["model_version"] == 2 and decision["actor_id"] == "bob"
    assert any(e["action"] == "model_update.propose" and e["outcome"] == "success"
               for e in events)


def test_rejection_keeps_the_current_version_and_allows_a_new_candidate(
    client: TestClient,
) -> None:
    project, dataset = _setup(client)
    state_url, updates_url = _urls(project, dataset)
    results = _observe_truth(client, project, dataset, HIGH)
    first = client.post(updates_url, headers=BOB, json={}).json()
    rejected = _decide(client, project, first["id"], False)
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert rejected.json()["model_version"] is None
    state = client.get(state_url, headers=BOB).json()
    assert state["active_version"] == 1 and state["history"] == []
    assert state["n_new_observations"] == 12

    second = client.post(updates_url, headers=BOB,
                         json={"exclude_result_ids": results[:2]})
    assert second.status_code == 201, second.text
    assert second.json()["new_result_ids"] == results[2:]
    assert second.json()["excluded_result_ids"] == sorted(results[:2])
    assert second.json()["n_rows_after"] == 40
    assert [u["status"] for u in client.get(state_url, headers=BOB).json()["updates"]] == [
        "rejected", "candidate"]
    oldest = client.get(state_url, headers=BOB, params={"updates_limit": 1}).json()
    assert oldest["updates"] == [rejected.json()]
    assert oldest["pending_update"] == second.json()
    assert oldest["next_version"] == 2
    next_page = client.get(
        state_url, headers=BOB, params={"updates_limit": 1, "updates_offset": 1},
    ).json()
    assert next_page["updates"] == [second.json()]
    assert client.get(
        state_url, headers=BOB, params={"updates_limit": 0},
    ).status_code == 422


def test_only_the_owner_decides_and_a_reason_is_required(client: TestClient) -> None:
    project, dataset = _setup(client, members=["carol"])
    _, updates_url = _urls(project, dataset)
    _observe_truth(client, project, dataset, HIGH)
    # A member may propose; deciding is the owner's.
    candidate = client.post(updates_url, headers=CAROL, json={})
    assert candidate.status_code == 201, candidate.text
    update = candidate.json()["id"]
    assert _decide(client, project, update, True, headers=CAROL).status_code == 403
    assert _decide(client, project, update, True, headers=ADMIN).status_code == 404
    assert _decide(client, project, update, True, reason="ok").status_code == 422
    blocked = _decide(client, project, update, True,
                      reason="Approve so we can increase pathogenicity next")
    assert blocked.status_code == 403
    assert _decide(client, project, "0" * 32, True).status_code == 404
    rollback = f"/api/v1/projects/{project}/datasets/{dataset}/model-rollback"
    assert client.post(rollback, headers=CAROL,
                       json={"to_version": 1, "reason": REASON}).status_code == 403
    state = client.get(_urls(project, dataset)[0], headers=BOB).json()
    assert state["active_version"] == 1 and state["updates"][0]["status"] == "candidate"
    assert state["is_owner"] is True
    member = client.get(_urls(project, dataset)[0], headers=CAROL).json()
    assert member["is_owner"] is False
    assert _decide(client, project, update, True).status_code == 200


def test_a_candidate_that_does_worse_cannot_be_approved(client: TestClient) -> None:
    project, dataset = _setup(client)
    _, updates_url = _urls(project, dataset)
    # Faulty "measurements" inside the range the dataset already covers: pure noise.
    rng = np.random.default_rng(7)
    for prediction in _predict(client, project, dataset, [5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5]):
        response = client.post(
            f"/api/v1/projects/{project}/predictions/{prediction['id']}/observations",
            headers=BOB, json={"value": float(rng.uniform(-40, 80)), "unit": "kPa"},
        )
        assert response.status_code == 201
    candidate = client.post(updates_url, headers=BOB, json={}).json()
    comparison = candidate["comparison"]
    assert comparison["retained_n"] == 30
    assert comparison["retained_rmse_candidate"] > 2 * comparison["retained_rmse_current"]
    assert comparison["verdict"] == "candidate_worse"
    assert "inconsistent" in comparison["message"]
    refused = _decide(client, project, candidate["id"], True)
    assert refused.status_code == 409
    assert refused.json()["detail"]["reason"] == "candidate_worse"
    assert client.get(_urls(project, dataset)[0], headers=BOB).json()["active_version"] == 1
    assert _decide(client, project, candidate["id"], False).status_code == 200


def test_rollback_restores_the_earlier_version_and_keeps_the_history(
    client: TestClient,
) -> None:
    project, dataset = _setup(client)
    state_url, updates_url = _urls(project, dataset)
    rollback = f"/api/v1/projects/{project}/datasets/{dataset}/model-rollback"
    original = _predict(client, project, dataset, [14.0])[0]
    _observe_truth(client, project, dataset, HIGH)
    update = client.post(updates_url, headers=BOB, json={}).json()["id"]
    assert _decide(client, project, update, True).status_code == 200

    body = {"to_version": 1, "reason": "Two of the new runs used the wrong batch."}
    assert client.post(rollback, headers=BOB, json={**body, "to_version": 2}).status_code == 409
    assert client.post(rollback, headers=BOB, json={**body, "to_version": 3}).status_code == 422
    done = client.post(rollback, headers=BOB, json=body)
    assert done.status_code == 201, done.text
    assert done.json()["kind"] == "rollback" and done.json()["update_id"] is None

    state = client.get(state_url, headers=BOB).json()
    assert state["active_version"] == 1 and state["n_training_rows"] == 30
    assert state["n_new_observations"] == 12
    assert [(h["model_version"], h["kind"]) for h in state["history"]] == [
        (2, "approval"), (1, "rollback")]
    assert state["updates"][0]["status"] == "approved"  # the record of v2 stays
    page = client.get(state_url, headers=BOB, params={
        "updates_limit": 1, "updates_offset": 1, "history_limit": 1, "history_offset": 1,
    }).json()
    assert page["updates"] == [] and page["history"] == state["history"][1:]
    assert page["active_version"] == 1 and page["next_version"] == 3
    assert page["pending_update"] is None
    assert client.get(
        state_url, headers=BOB, params={"history_offset": -1},
    ).status_code == 422
    restored = _predict(client, project, dataset, [14.0])[0]
    assert restored["model_version"] == "0.1.0"
    assert restored["central"] == original["central"]

    forward = client.post(rollback, headers=BOB, json={**body, "to_version": 2})
    assert forward.status_code == 201 and forward.json()["update_id"] == update
    assert _predict(client, project, dataset, [14.0])[0]["model_version"] == "0.1.0+data.v2"

    # A later approval gets a new number; numbers are never reused.
    _observe_truth(client, project, dataset, [9.2, 9.8, 10.2, 10.8, 11.2, 11.8], seed=2)
    third = client.post(updates_url, headers=BOB, json={}).json()
    assert third["base_version"] == 2 and len(third["new_result_ids"]) == 6
    assert len(third["result_ids"]) == 18
    if third["comparison"]["verdict"] != "candidate_worse":
        assert _decide(client, project, third["id"], True).json()["model_version"] == 3


def test_a_stale_candidate_cannot_be_approved(client: TestClient) -> None:
    project, dataset = _setup(client)
    _, updates_url = _urls(project, dataset)
    rollback = f"/api/v1/projects/{project}/datasets/{dataset}/model-rollback"
    _observe_truth(client, project, dataset, HIGH)
    first = client.post(updates_url, headers=BOB, json={}).json()["id"]
    assert _decide(client, project, first, True).status_code == 200
    _observe_truth(client, project, dataset, [9.2, 9.8, 10.2, 10.8, 11.2, 11.8], seed=2)
    second = client.post(updates_url, headers=BOB, json={}).json()
    assert second["base_version"] == 2
    assert client.post(rollback, headers=BOB,
                       json={"to_version": 1, "reason": REASON}).status_code == 201
    stale = _decide(client, project, second["id"], True)
    assert stale.status_code == 409 and stale.json()["detail"]["reason"] == "stale"


def test_versions_survive_a_restart_and_altered_training_data_are_refused(
    clean_db: str, tmp_path: Path
) -> None:
    with TestClient(create_app(make_settings(tmp_path / "a", clean_db))) as first:
        project, dataset = _setup(first)
        results = _observe_truth(first, project, dataset, HIGH)
        update = first.post(_urls(project, dataset)[1], headers=BOB, json={}).json()
        assert _decide(first, project, update["id"], True).status_code == 200
        value = _predict(first, project, dataset, [14.0])[0]["central"]

    with TestClient(create_app(make_settings(tmp_path / "b", clean_db))) as second:
        state = second.get(_urls(project, dataset)[0], headers=BOB).json()
        assert state["active_version"] == 2
        assert state["updates"][0]["training_sha256"] == update["training_sha256"]
        assert _predict(second, project, dataset, [14.0])[0]["central"] == value

        engine = make_engine(clean_db)
        with engine.begin() as connection:
            connection.execute(text(
                "UPDATE experimental_results SET snapshot = jsonb_set(snapshot, "
                "'{observed,stiffness,value}', '99.0') WHERE id = :id"
            ), {"id": results[0]})
        engine.dispose()

        url = f"/api/v1/projects/{project}/datasets/{dataset}/predictions"
        refused = second.post(url, headers=BOB,
                              json={"query_points": [{"concentration": 14.0}]})
        assert refused.status_code == 409 and "approved hash" in refused.json()["detail"]
        rollback = f"/api/v1/projects/{project}/datasets/{dataset}/model-rollback"
        assert second.post(rollback, headers=BOB,
                           json={"to_version": 1, "reason": REASON}).status_code == 201
        assert second.post(url, headers=BOB,
                           json={"query_points": [{"concentration": 14.0}]}).status_code == 201


def test_monitoring_reports_drift_for_the_active_version_only(client: TestClient) -> None:
    project, dataset = _setup(client)
    url = f"/api/v1/projects/{project}/datasets/{dataset}/monitoring"
    empty = client.get(url, headers=BOB).json()
    assert empty["data_version"] == 1
    assert empty["drift"]["assessed"] is False and empty["drift"]["n"] == 0
    assert empty["calibration"]["assessed"] is False
    assert client.get(url, headers=CAROL).status_code == 404

    # Inside the data the model is right; the "process" then drifts away from it.
    points = [5.2 + 0.25 * i for i in range(14)]
    for step, prediction in enumerate(_predict(client, project, dataset, points)):
        value = prediction["central"]["stiffness"]["value"] + 0.02 + 0.25 * step
        assert client.post(
            f"/api/v1/projects/{project}/predictions/{prediction['id']}/observations",
            headers=BOB, json={"value": value, "unit": "kPa"},
        ).status_code == 201
    report = client.get(url, headers=BOB).json()
    assert report["drift"]["n"] == 14 and report["drift"]["assessed"] is True
    assert report["drift"]["drift_suspected"] is True
    assert report["drift"]["trend_p_value"] < 0.025
    assert report["calibration"]["assessed"] is False  # fewer than 19, and drifting
    assert report["calibration"]["observed_coverage"] < 0.95

    # A new data version starts with a clean record: old errors are not held against it.
    update = client.post(_urls(project, dataset)[1], headers=BOB, json={}).json()
    if update["comparison"]["verdict"] != "candidate_worse":
        assert _decide(client, project, update["id"], True).status_code == 200
        fresh = client.get(url, headers=BOB).json()
        assert fresh["data_version"] == 2 and fresh["drift"]["n"] == 0


def test_monitoring_starts_afresh_after_an_approved_update(client: TestClient) -> None:
    project, dataset = _setup(client)
    url = f"/api/v1/projects/{project}/datasets/{dataset}/monitoring"
    _observe_truth(client, project, dataset, HIGH)
    assert client.get(url, headers=BOB).json()["drift"]["n"] == 12
    update = client.post(_urls(project, dataset)[1], headers=BOB, json={}).json()
    assert _decide(client, project, update["id"], True).status_code == 200
    fresh = client.get(url, headers=BOB).json()
    assert fresh["data_version"] == 2 and fresh["drift"]["n"] == 0
    _observe_truth(client, project, dataset, [10.0, 12.0], seed=3)
    assert client.get(url, headers=BOB).json()["drift"]["n"] == 2


def _noisy_observations(
    client: TestClient, project: str, dataset: str, n: int = 24
) -> list[str]:
    """Observations scattered about three times wider than the model expects, in no
    particular order: intervals too narrow, but no drift."""
    rng = np.random.default_rng(11)
    points = [5.1 + 3.8 * i / (n - 1) for i in range(n)]
    ids = []
    for prediction in _predict(client, project, dataset, points):
        value = prediction["central"]["stiffness"]["value"] + rng.normal(0, 0.6)
        response = client.post(
            f"/api/v1/projects/{project}/predictions/{prediction['id']}/observations",
            headers=BOB, json={"value": value, "unit": "kPa"},
        )
        assert response.status_code == 201
        ids.append(response.json()["result"]["id"])
    return ids


def _half_width(prediction: dict[str, Any]) -> float:
    interval = next(u for u in prediction["uncertainty"]["stiffness"]
                    if u["interval_lower"] is not None)
    return float(interval["interval_upper"] - interval["interval_lower"]) / 2


def test_owner_applies_and_withdraws_an_interval_factor(client: TestClient) -> None:
    project, dataset = _setup(client)
    base = f"/api/v1/projects/{project}/datasets/{dataset}"
    monitoring_url, apply_url = f"{base}/monitoring", f"{base}/interval-calibration"
    body = {"expected_factor": 2.0, "reason": "Intervals too narrow on 24 runs."}

    too_few = client.post(apply_url, headers=BOB, json=body)
    assert too_few.status_code == 409
    assert too_few.json()["detail"]["reason"] == "not_estimable"
    assert client.post(f"{apply_url}/withdraw", headers=BOB,
                       json={"reason": body["reason"]}).status_code == 409

    before = _predict(client, project, dataset, [7.0])[0]
    _noisy_observations(client, project, dataset)
    report = client.get(monitoring_url, headers=BOB).json()
    assert report["drift"]["drift_suspected"] is False
    assert report["applied_factor"] == 1.0 and report["calibration_history"] == []
    factor = report["calibration"]["factor"]
    assert report["calibration"]["assessed"] is True and factor > 1.5
    assert report["calibration"]["observed_coverage"] < 0.8

    changed = client.post(apply_url, headers=BOB, json={**body, "expected_factor": factor * 1.01})
    assert changed.status_code == 409
    assert changed.json()["detail"]["reason"] == "estimate_changed"
    applied = client.post(apply_url, headers=BOB, json={**body, "expected_factor": factor})
    assert applied.status_code == 201, applied.text
    entry = applied.json()
    assert entry["kind"] == "apply" and entry["factor"] == factor
    assert entry["model_version"] == 1 and entry["n_observations"] == 24
    assert entry["decided_by"] == "bob" and entry["interval_level"] == 0.95

    after = _predict(client, project, dataset, [7.0])[0]
    assert after["central"] == before["central"]
    assert abs(_half_width(after) - factor * _half_width(before)) < 1e-9
    assert f"interval_factor={factor!r}" in after["constraints"]
    assert f"interval_calibration_id={entry['id']}" in after["constraints"]
    methods = {u["method"] for u in after["uncertainty"]["stiffness"]}
    assert "prediction_interval_conformal_scaled" in methods
    stds = lambda p: sorted(u["std"] for u in p["uncertainty"]["stiffness"] if u["std"])  # noqa: E731
    assert stds(after) == stds(before)  # the model's own uncertainty is not rewritten
    assert any("rescaled" in text for text in after["limitations"])
    stored = client.get(f"/api/v1/projects/{project}/predictions/{before['id']}",
                        headers=BOB).json()
    assert stored["prediction"] == before  # stored predictions are not touched

    # Monitoring keeps judging the model's own intervals: observing a prediction that
    # carries the factor does not shrink the next estimate by that factor.
    value = after["central"]["stiffness"]["value"] + 0.9 * _half_width(after)
    assert client.post(
        f"/api/v1/projects/{project}/predictions/{after['id']}/observations",
        headers=BOB, json={"value": value, "unit": "kPa"},
    ).json()["comparison"]["inside_interval"] is True
    later = client.get(monitoring_url, headers=BOB).json()
    assert later["applied_factor"] == factor and later["applied_calibration_id"] == entry["id"]
    assert later["calibration"]["n"] == 25
    assert later["calibration"]["factor"] >= 0.9 * factor

    withdrawn = client.post(f"{apply_url}/withdraw", headers=BOB,
                            json={"reason": "Instrument noise was fixed."})
    assert withdrawn.status_code == 201 and withdrawn.json()["factor"] == 1.0
    plain = _predict(client, project, dataset, [7.0])[0]
    assert abs(_half_width(plain) - _half_width(before)) < 1e-12
    assert not any(c.startswith("interval_factor") for c in plain["constraints"])
    history = client.get(monitoring_url, headers=BOB).json()
    assert history["applied_factor"] == 1.0
    assert [c["kind"] for c in history["calibration_history"]] == ["apply", "withdraw"]
    first_page = client.get(
        monitoring_url, headers=BOB, params={"limit": 1, "offset": 0},
    ).json()
    assert first_page["calibration_history"] == [entry]
    assert first_page["applied_factor"] == 1.0 and first_page["applied_calibration_id"] is None
    second_page = client.get(
        monitoring_url, headers=BOB, params={"limit": 1, "offset": 1},
    ).json()
    assert second_page["calibration_history"] == [withdrawn.json()]
    assert client.get(
        monitoring_url, headers=BOB, params={"limit": 201},
    ).status_code == 422

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "interval_calibration.apply" and e["outcome"] == "success"
               and e["details"]["factor"] == factor for e in events)


def test_interval_factor_is_the_owners_decision_and_belongs_to_one_version(
    client: TestClient,
) -> None:
    project, dataset = _setup(client, members=["carol"])
    base = f"/api/v1/projects/{project}/datasets/{dataset}"
    noisy = _noisy_observations(client, project, dataset)
    factor = client.get(f"{base}/monitoring", headers=BOB).json()["calibration"]["factor"]
    body = {"expected_factor": factor, "reason": "Intervals too narrow on 24 runs."}
    assert client.post(f"{base}/interval-calibration", headers=CAROL, json=body).status_code == 403
    assert client.post(f"{base}/interval-calibration", headers=BOB,
                       json={**body, "reason": "short"}).status_code == 422
    assert client.post(f"{base}/interval-calibration", headers=BOB, json=body).status_code == 201
    assert client.post(f"{base}/interval-calibration/withdraw", headers=CAROL,
                       json={"reason": body["reason"]}).status_code == 403

    # A new data version does not inherit a factor estimated for another one.
    # (The noisy runs are left out of the update, which then adds the informative ones.)
    _observe_truth(client, project, dataset, HIGH)
    update = client.post(f"{base}/model-updates", headers=BOB,
                         json={"exclude_result_ids": noisy}).json()
    assert update["comparison"]["verdict"] == "improvement_supported"
    assert _decide(client, project, update["id"], True).status_code == 200
    report = client.get(f"{base}/monitoring", headers=BOB).json()
    assert report["data_version"] == 2 and report["applied_factor"] == 1.0
    fresh = _predict(client, project, dataset, [7.0])[0]
    assert not any(c.startswith("interval_factor") for c in fresh["constraints"])
    rollback = client.post(f"{base}/model-rollback", headers=BOB,
                           json={"to_version": 1, "reason": "Back to the calibrated version."})
    assert rollback.status_code == 201
    assert client.get(f"{base}/monitoring", headers=BOB).json()["applied_factor"] == factor


def test_a_refit_that_loses_structure_of_the_old_rows_is_refused_even_if_better_elsewhere(
    client: TestClient,
) -> None:
    """Known limit of the retained-data guard, recorded as it behaves. The old rows carry
    a smooth ripple (not noise) that the current model captures; the refit over the wider
    range loses it. The candidate is far better on the new points and is still refused."""
    import math

    low = [5 + 4 * k / 29 for k in range(30)]
    ripple = [0.2 * math.sin(2 * math.pi * k / 8) for k in range(30)]
    project = client.post("/api/v1/projects", headers=BOB, json={"name": "p"}).json()["id"]
    dataset = client.post(f"/api/v1/projects/{project}/datasets", headers=BOB, json={
        "name": "rippled (synthetic)", "is_synthetic": True,
        "inputs": [{"name": "concentration", "unit": "percent", "values": low}],
        "output": {"name": "stiffness", "unit": "kPa",
                   "values": [truth(c) + r for c, r in zip(low, ripple, strict=True)]},
    }).json()["id"]
    _observe_truth(client, project, dataset, HIGH)

    proposed = client.post(_urls(project, dataset)[1], headers=BOB, json={})
    assert proposed.status_code == 201, proposed.text
    comparison = proposed.json()["comparison"]
    assert comparison["candidate_rmse"] < comparison["current_rmse"] / 5
    assert comparison["retained_rmse_current"] < 0.05  # the ripple is learned, not noise
    assert comparison["retained_rmse_candidate"] > 2 * comparison["retained_rmse_current"]
    assert comparison["verdict"] == "candidate_worse"
    assert "rows it already had" in comparison["message"]


def test_a_grouped_dataset_keeps_its_groups_through_an_update(client: TestClient) -> None:
    """Each approved observation joins the data as a group of its own."""
    project = client.post("/api/v1/projects", headers=BOB, json={"name": "p"}).json()["id"]
    created = client.post(f"/api/v1/projects/{project}/datasets", headers=BOB, json={
        **_table(), "groups": [f"batch {i // 3}" for i in range(30)],
    })
    assert created.status_code == 201, created.text
    dataset = created.json()["id"]
    first = client.post(
        f"/api/v1/projects/{project}/datasets/{dataset}/predictions", headers=BOB,
        json={"query_points": [{"concentration": 8.0}]},
    ).json()["report"]["data"]["split"]
    assert first["kind"] == "grouped" and first["n_groups"] == 10

    _observe_truth(client, project, dataset, HIGH)
    state_url, updates_url = _urls(project, dataset)
    proposed = client.post(updates_url, headers=BOB, json={})
    assert proposed.status_code == 201, proposed.text
    assert proposed.json()["comparison"]["verdict"] == "improvement_supported"
    assert _decide(client, project, proposed.json()["id"], approve=True).status_code == 200
    assert client.get(state_url, headers=BOB).json()["active_version"] == 2

    second = client.post(
        f"/api/v1/projects/{project}/datasets/{dataset}/predictions", headers=BOB,
        json={"query_points": [{"concentration": 12.0}]},
    )
    assert second.status_code == 201, second.text
    split = second.json()["report"]["data"]["split"]
    assert split["kind"] == "grouped" and split["n_groups"] == 10 + len(HIGH)
    assert second.json()["predictions"][0]["model_version"].endswith("+data.v2")
