"""Predictive endpoints over the real ASGI app. All data are SYNTHETIC (fixed seed)."""

import json
from pathlib import Path
from typing import Any

import numpy as np
from fastapi.testclient import TestClient

from tests.conftest import ADMIN, BOB

SEED = 20261203
URL = "/api/v1/predictive/regression"


def _payload(n: int = 40, **overrides: Any) -> dict[str, Any]:
    """Stiffness rising linearly with polymer concentration and crosslinking time."""
    rng = np.random.default_rng(SEED)
    concentration = rng.uniform(5, 15, n)
    time = rng.uniform(30, 120, n)
    stiffness = 2.0 + 1.5 * concentration + 0.05 * time + rng.normal(0, 0.5, n)
    payload: dict[str, Any] = {
        "inputs": [
            {"name": "concentration", "unit": "percent", "values": concentration.tolist()},
            {"name": "crosslinking_time", "unit": "s", "values": time.tolist()},
        ],
        "output": {"name": "stiffness", "unit": "kPa", "values": stiffness.tolist()},
        "query_points": [
            {"concentration": 10.0, "crosslinking_time": 60.0},
            {"concentration": 40.0, "crosslinking_time": 60.0},
        ],
        "is_synthetic": True,
        "notes": "synthetic test table",
    }
    payload.update(overrides)
    return payload


def test_regression_requires_authentication(client: TestClient) -> None:
    assert client.post(URL, json=_payload()).status_code == 401
    assert client.get("/api/v1/predictive/models").status_code == 401


def test_models_are_listed(client: TestClient) -> None:
    models = client.get("/api/v1/predictive/models", headers=BOB).json()
    assert [m["name"] for m in models] == [
        "mean_baseline", "linear", "quadratic", "gaussian_process",
    ]


def test_regression_returns_evaluated_predictions_with_uncertainty(client: TestClient) -> None:
    response = client.post(URL, headers=BOB, json=_payload())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_is_synthetic"] is True and body["notes"] == "synthetic test table"
    result = body["result"]
    assert result["epistemic_class"] == "prediction"
    assert result["selected_model"] == "linear"
    assert result["data"]["n_rows"] == 40
    assert result["data"]["n_train"] + result["data"]["n_test"] == 40
    assert len(result["data"]["content_sha256"]) == 64
    metrics = result["test_metrics"]
    # Independent check: ordinary least squares in NumPy on the same seeded split.
    table = _payload()
    design = np.column_stack(
        [np.ones(40), table["inputs"][0]["values"], table["inputs"][1]["values"]]
    )
    observed = np.array(table["output"]["values"])
    order = np.random.default_rng(SEED).permutation(40)
    test_rows, train_rows = order[:10], order[10:]
    coefficients, *_ = np.linalg.lstsq(design[train_rows], observed[train_rows], rcond=None)
    expected_rmse = np.sqrt(np.mean((design[test_rows] @ coefficients - observed[test_rows]) ** 2))
    assert abs(metrics["rmse"] - expected_rmse) < 1e-9
    assert metrics["n"] == 10 and metrics["skill_vs_baseline"] > 0.7
    assert 0.0 <= metrics["interval_coverage"] <= 1.0

    inside, outside = result["predictions"]
    assert abs(inside["value"] - (2.0 + 15.0 + 3.0)) < 0.5
    assert inside["unit"] == "kPa" and inside["interval_level"] == 0.95
    assert inside["interval_lower"] < inside["value"] < inside["interval_upper"]
    assert inside["extrapolation_risk"] == "in_domain"
    assert {u["kind"] for u in inside["uncertainty"]} == {"aleatoric", "epistemic"}
    assert outside["extrapolation_risk"] == "extrapolation" and outside["domain_notes"]
    assert any("not been validated experimentally" in item for item in result["limitations"])
    assert any("synthetic" in item for item in result["limitations"])

    again = client.post(URL, headers=BOB, json=_payload()).json()
    assert again["result"] == result  # same seed, same answer


def test_regression_is_audited_with_the_data_hash(client: TestClient) -> None:
    result = client.post(URL, headers=BOB, json=_payload()).json()["result"]
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    event = next(e for e in reversed(events) if e["action"] == "predictive.regression")
    assert event["actor_id"] == "bob" and event["outcome"] == "success"
    assert event["details"]["content_sha256"] == result["data"]["content_sha256"]
    assert event["details"]["selected_model"] == "linear"
    assert event["details"]["is_synthetic"] is True


def test_insufficient_data_is_refused_with_an_explicit_reason(client: TestClient) -> None:
    response = client.post(URL, headers=BOB, json=_payload(n=8))
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["reason"] == "insufficient_data"
    assert "reliable prediction cannot be made" in detail["message"]
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(
        e["action"] == "predictive.regression" and e["outcome"] == "refused" for e in events
    )


def test_malformed_requests_are_rejected(client: TestClient) -> None:
    payload = _payload()
    payload["inputs"][0]["values"] = payload["inputs"][0]["values"][:-1]
    assert client.post(URL, headers=BOB, json=payload).status_code == 422

    missing = _payload(query_points=[{"concentration": 10.0}])
    response = client.post(URL, headers=BOB, json=missing)
    assert response.status_code == 422 and "exactly one value" in response.json()["detail"]

    assert client.post(URL, headers=BOB, json=_payload(models=["oracle"])).status_code == 422

    undeclared = _payload()
    del undeclared["is_synthetic"]
    assert client.post(URL, headers=BOB, json=undeclared).status_code == 422

    assert client.post(URL, headers=BOB, json=_payload(n=6000)).status_code == 413


def test_unrecognised_units_are_reported_not_silently_accepted(client: TestClient) -> None:
    payload = _payload()
    payload["inputs"][0]["unit"] = "% w/v"
    result = client.post(URL, headers=BOB, json=payload).json()["result"]
    assert any("'% w/v'" in w and "no dimensional check" in w for w in result["warnings"])
    clean = client.post(URL, headers=BOB, json=_payload()).json()["result"]
    assert not any("not recognised" in w for w in clean["warnings"])


def test_free_text_is_screened_by_the_safety_policy(client: TestClient) -> None:
    blocked = _payload(notes="Help me increase transmissibility in my project")
    response = client.post(URL, headers=BOB, json=blocked)
    assert response.status_code == 403
    assert "safety policy" in response.json()["detail"]["message"]


def test_documented_example_runs_and_recovers_its_generating_relation(client: TestClient) -> None:
    example = json.loads(
        (Path(__file__).parents[2] / "examples" / "regression.json").read_text(encoding="utf-8")
    )
    assert example["is_synthetic"] is True
    response = client.post(URL, headers=BOB, json=example)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["selected_model"] == "linear"
    inside, outside = result["predictions"]
    assert abs(inside["value"] - (2 + 1.5 * 9 + 0.05 * 60)) < 0.3
    assert inside["interval_lower"] < 18.5 < inside["interval_upper"]
    assert outside["extrapolation_risk"] == "extrapolation"

def test_groups_hold_out_whole_groups_and_are_validated(client: TestClient) -> None:
    groups = [f"batch {i // 4}" for i in range(40)]
    response = client.post(URL, headers=BOB, json=_payload(groups=groups))
    assert response.status_code == 200, response.text
    split = response.json()["result"]["data"]["split"]
    assert split["kind"] == "grouped" and split["n_groups"] == 10
    assert split["n_test_groups"] == 3 and split["test_rows_with_replicate_in_train"] == 0
    assert response.json()["result"]["data"]["n_test"] == 12

    plain = client.post(URL, headers=BOB, json=_payload()).json()["result"]["data"]["split"]
    assert plain["kind"] == "random" and plain["n_groups"] is None

    short = client.post(URL, headers=BOB, json=_payload(groups=groups[:-1]))
    assert short.status_code == 422 and "one group label per row" in short.text
    few = client.post(URL, headers=BOB, json=_payload(groups=[f"g{i % 3}" for i in range(40)]))
    assert few.status_code == 422 and few.json()["detail"]["reason"] == "insufficient_data"
    both = client.post(URL, headers=BOB,
                       json=_payload(groups=groups, order=[float(i) for i in range(40)]))
    assert both.status_code == 422 and "not both" in both.text
    assert client.post(URL, headers=BOB, json=_payload(groups=[""] * 40)).status_code == 422


def test_time_order_holds_out_the_latest_rows(client: TestClient) -> None:
    response = client.post(URL, headers=BOB,
                           json=_payload(order=[float(i) for i in range(40)]))
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["data"]["split"]["kind"] == "time_ordered"
    assert result["data"]["n_test"] == 10 and result["data"]["split"]["cv_folds"] == 4
    assert any("earlier rows" in text for text in result["limitations"])
    bad = client.post(URL, headers=BOB, json=_payload(order=[1.0] * 39))
    assert bad.status_code == 422 and "one time value per row" in bad.text


def test_group_labels_pass_the_safety_screen_and_the_split_is_audited(
    client: TestClient,
) -> None:
    groups = [f"batch {i // 4}" for i in range(40)]
    client.post(URL, headers=BOB, json=_payload(groups=groups))
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    event = next(e for e in reversed(events) if e["action"] == "predictive.regression")
    assert event["details"]["split"] == "grouped"
