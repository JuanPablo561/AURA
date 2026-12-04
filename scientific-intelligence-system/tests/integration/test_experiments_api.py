"""Stored datasets, frozen predictions and their comparison with later observations.

Runs against both stores (in-memory and PostgreSQL). All data are SYNTHETIC.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import text

from sis.api.app import create_app
from sis.repositories.database import make_engine
from tests.conftest import ADMIN, BOB, CAROL, make_settings

SEED = 20261203


def _table(n: int = 40) -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    concentration = rng.uniform(5, 15, n)
    time = rng.uniform(30, 120, n)
    stiffness = 2.0 + 1.5 * concentration + 0.05 * time + rng.normal(0, 0.5, n)
    return {
        "name": "hydrogel stiffness (synthetic)",
        "inputs": [
            {"name": "concentration", "unit": "percent", "values": concentration.tolist()},
            {"name": "crosslinking_time", "unit": "s", "values": time.tolist()},
        ],
        "output": {"name": "stiffness", "unit": "kPa", "values": stiffness.tolist()},
        "is_synthetic": True,
    }


QUERY = {"query_points": [{"concentration": 10.0, "crosslinking_time": 60.0}]}  # truth: 20 kPa


def _project(client: TestClient, headers: dict[str, str] = BOB) -> str:
    return str(client.post("/api/v1/projects", headers=headers, json={"name": "p"}).json()["id"])


def _dataset(client: TestClient, project: str, **changes: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project}/datasets", headers=BOB, json={**_table(), **changes}
    )
    assert response.status_code in (200, 201), response.text
    return dict(response.json())


def _predict(client: TestClient, project: str, dataset: str, **body: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project}/datasets/{dataset}/predictions", headers=BOB,
        json={**QUERY, **body},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def _observe(client: TestClient, project: str, prediction: str, **body: Any) -> Any:
    return client.post(
        f"/api/v1/projects/{project}/predictions/{prediction}/observations", headers=BOB,
        json=body,
    )


def test_dataset_is_stored_once_listed_and_isolated(client: TestClient) -> None:
    project = _project(client)
    url = f"/api/v1/projects/{project}/datasets"
    first = client.post(url, headers=BOB, json=_table())
    assert first.status_code == 201, first.text
    dataset = first.json()
    assert dataset["n_rows"] == 40 and dataset["is_synthetic"] is True
    assert dataset["provenance"]["is_synthetic"] is True
    assert dataset["provenance"]["created_by"] == "bob"
    assert [v["role"] for v in dataset["variables"]] == ["input", "input", "output"]
    assert len(dataset["content_sha256"]) == 64

    again = client.post(url, headers=BOB, json=_table())
    assert again.status_code == 200 and again.json()["id"] == dataset["id"]
    assert [d["id"] for d in client.get(url, headers=BOB).json()] == [dataset["id"]]

    detail = client.get(f"{url}/{dataset['id']}", headers=BOB).json()
    assert detail["dataset"] == dataset
    assert detail["columns"]["stiffness"] == _table()["output"]["values"]

    assert client.get(url, headers=CAROL).status_code == 404
    assert client.get(f"{url}/{dataset['id']}", headers=CAROL).status_code == 404
    other = _project(client)
    assert client.get(f"/api/v1/projects/{other}/datasets/{dataset['id']}",
                      headers=BOB).status_code == 404


def test_malformed_datasets_are_rejected(client: TestClient) -> None:
    project = _project(client)
    url = f"/api/v1/projects/{project}/datasets"
    ragged = _table()
    ragged["inputs"][0]["values"] = ragged["inputs"][0]["values"][:-1]
    assert client.post(url, headers=BOB, json=ragged).status_code == 422
    unlabelled = _table()
    del unlabelled["is_synthetic"]
    assert client.post(url, headers=BOB, json=unlabelled).status_code == 422
    duplicate = _table()
    duplicate["inputs"][1]["name"] = "concentration"
    assert client.post(url, headers=BOB, json=duplicate).status_code == 422


def test_datasets_can_be_paged_and_read_without_columns(client: TestClient) -> None:
    project = _project(client)
    entries = [_dataset(client, project, **_table(n)) for n in (20, 30, 40)]
    url = f"/api/v1/projects/{project}/datasets"
    assert client.get(url, headers=BOB).json() == entries
    assert client.get(url, headers=BOB, params={"limit": 1, "offset": 1}).json() == entries[1:2]
    assert client.get(url, headers=BOB, params={"limit": 1, "offset": 3}).json() == []
    assert client.get(
        url, headers=BOB, params={"newest_first": "true", "limit": 2},
    ).json() == entries[1:][::-1]
    assert client.get(url, headers=CAROL, params={"limit": 1}).status_code == 404
    for params in ({"limit": 0}, {"limit": 201}, {"offset": -1}, {"offset": 2**63}):
        assert client.get(url, headers=BOB, params=params).status_code == 422

    detail_url = f"{url}/{entries[0]['id']}"
    params = {"include_columns": "false"}
    assert client.get(detail_url, headers=BOB, params=params).json() == {
        "dataset": entries[0], "columns": {},
    }
    assert client.get(detail_url, headers=CAROL, params=params).status_code == 404
    other = _project(client)
    assert client.get(
        f"/api/v1/projects/{other}/datasets/{entries[0]['id']}", headers=BOB, params=params,
    ).status_code == 404


def test_prediction_from_a_stored_dataset_is_frozen_and_traceable(client: TestClient) -> None:
    project = _project(client)
    dataset = _dataset(client, project)
    body = _predict(client, project, dataset["id"])

    (prediction,) = body["predictions"]
    assert prediction["kind"] == "quantitative"
    assert prediction["dataset_ids"] == [dataset["id"]]
    assert prediction["model_id"] == body["report"]["selected_model"] == "linear"
    assert prediction["model_version"] == body["report"]["engine_version"]
    assert prediction["frozen_at"] and len(prediction["frozen_sha256"]) == 64
    assert prediction["provenance"]["is_synthetic"] is True
    assert prediction["inputs"]["concentration"] == {"value": 10.0, "unit": "percent"}
    central = prediction["central"]["stiffness"]
    assert central["unit"] == "kPa" and abs(central["value"] - 20.0) < 0.5
    kinds = {u["kind"] for u in prediction["uncertainty"]["stiffness"]}
    assert kinds == {"aleatoric", "epistemic", "model"}
    assert prediction["extrapolation_risk"] == "in_domain"
    assert body["evaluation"]["split"] == "test"
    assert body["evaluation"]["dataset_id"] == dataset["id"]
    assert body["evaluation"]["metrics"]["rmse"] == body["report"]["test_metrics"]["rmse"]

    # Same numbers as the stateless endpoint for the same table and seed.
    table = _table()
    stateless = client.post("/api/v1/predictive/regression", headers=BOB, json={
        "inputs": table["inputs"], "output": table["output"], "is_synthetic": True, **QUERY,
    }).json()["result"]
    assert stateless["predictions"][0]["value"] == central["value"]
    assert stateless["data"]["content_sha256"] == dataset["content_sha256"]

    base = f"/api/v1/projects/{project}/predictions"
    detail = client.get(f"{base}/{prediction['id']}", headers=BOB).json()
    assert detail["prediction"] == prediction and detail["intact"] is True
    assert detail["evaluation"] == body["evaluation"] and detail["observations"] == []
    assert [p["id"] for p in client.get(base, headers=BOB).json()] == [prediction["id"]]
    assert client.get(f"{base}/{prediction['id']}", headers=CAROL).status_code == 404

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    event = next(e for e in reversed(events) if e["action"] == "prediction.create")
    assert event["project_id"] == project and event["details"]["dataset_id"] == dataset["id"]


def test_prediction_needs_points_and_enough_data(client: TestClient) -> None:
    project = _project(client)
    small = _table(n=8)
    dataset = client.post(f"/api/v1/projects/{project}/datasets", headers=BOB, json=small).json()
    url = f"/api/v1/projects/{project}/datasets/{dataset['id']}/predictions"
    refused = client.post(url, headers=BOB, json=QUERY)
    assert refused.status_code == 422
    assert refused.json()["detail"]["reason"] == "insufficient_data"
    assert client.post(url, headers=BOB, json={"query_points": []}).status_code == 422
    assert client.get(f"/api/v1/projects/{project}/predictions", headers=BOB).json() == []
    missing = f"/api/v1/projects/{project}/datasets/{'0' * 32}/predictions"
    assert client.post(missing, headers=BOB, json=QUERY).status_code == 404


def test_observation_is_compared_with_the_frozen_prediction(client: TestClient) -> None:
    project = _project(client)
    dataset = _dataset(client, project)
    prediction = _predict(client, project, dataset["id"])["predictions"][0]
    predicted = prediction["central"]["stiffness"]["value"]

    response = _observe(client, project, prediction["id"], value=20.4, unit="kPa")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["result"]["authorized_by"] == "bob"
    assert body["result"]["prediction_id"] == prediction["id"]
    comparison = body["comparison"]
    assert comparison["observed"] == 20.4 and comparison["unit"] == "kPa"
    assert abs(comparison["error"] - (predicted - 20.4)) < 1e-12
    assert comparison["inside_interval"] is True
    assert comparison["retrospective"] is False

    # Same quantity in another unit is converted, not compared as a bare number.
    in_pa = _observe(client, project, prediction["id"], value=20400.0, unit="Pa").json()
    assert abs(in_pa["comparison"]["observed"] - 20.4) < 1e-9
    assert in_pa["result"]["observed"]["stiffness"] == {"value": 20400.0, "unit": "Pa"}

    wrong = _observe(client, project, prediction["id"], value=20.4, unit="s")
    assert wrong.status_code == 422 and "kPa" in wrong.json()["detail"]
    far = _observe(client, project, prediction["id"], value=45.0, unit="kPa").json()
    assert far["comparison"]["inside_interval"] is False

    detail = client.get(
        f"/api/v1/projects/{project}/predictions/{prediction['id']}", headers=BOB
    ).json()
    assert len(detail["observations"]) == 3

    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert _observe(client, project, prediction["id"], value=20.0, unit="kPa",
                    observed_at=future).status_code == 422
    naive = _observe(client, project, prediction["id"], value=20.0, unit="kPa",
                     observed_at="2020-01-01T00:00:00")
    assert naive.status_code == 201 and naive.json()["comparison"]["retrospective"] is True
    assert _observe(client, project, "0" * 32, value=1.0, unit="kPa").status_code == 404


def test_assessment_uses_only_observations_made_after_the_prediction(
    client: TestClient,
) -> None:
    project = _project(client)
    dataset = _dataset(client, project)
    url = f"/api/v1/projects/{project}/prediction-assessment"
    empty = client.get(url, headers=BOB).json()
    assert empty["n_compared"] == 0 and empty["rmse"] is None
    assert "No observation" in empty["message"]

    points = [{"concentration": c, "crosslinking_time": 60.0} for c in (8.0, 10.0, 12.0)]
    predictions = _predict(client, project, dataset["id"], query_points=points)["predictions"]
    errors = [0.3, -0.5, 0.1]  # predicted minus observed
    for prediction, error in zip(predictions, errors, strict=True):
        value = prediction["central"]["stiffness"]["value"] - error
        assert _observe(client, project, prediction["id"], value=value, unit="kPa"
                        ).status_code == 201
    earlier = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    old = _observe(client, project, predictions[0]["id"], value=99.0, unit="kPa",
                   observed_at=earlier).json()
    assert old["comparison"]["retrospective"] is True

    assessment = client.get(url, headers=BOB).json()
    assert assessment["n_predictions"] == 3 and assessment["n_compared"] == 3
    assert assessment["n_retrospective_excluded"] == 1
    assert abs(assessment["mae"] - 0.3) < 1e-9
    assert abs(assessment["rmse"] - np.sqrt((0.09 + 0.25 + 0.01) / 3)) < 1e-9
    assert abs(assessment["bias"] - (-0.1 / 3)) < 1e-9
    assert assessment["interval_coverage"] == 1.0
    assert assessment["recalibration_suggested"] is False
    scoped = client.get(url, headers=BOB, params={"dataset_id": "0" * 32}).json()
    assert scoped["n_predictions"] == 0


def test_dataset_with_predictions_cannot_be_deleted_but_the_project_can(
    client: TestClient,
) -> None:
    project = _project(client)
    used = _dataset(client, project)
    unused = _dataset(client, project, name="other", notes="second table",
                      output={**_table()["output"], "name": "modulus"})
    assert unused["id"] != used["id"]
    prediction = _predict(client, project, used["id"])["predictions"][0]
    _observe(client, project, prediction["id"], value=20.0, unit="kPa")

    url = f"/api/v1/projects/{project}/datasets"
    assert client.delete(f"{url}/{unused['id']}", headers=BOB).status_code == 204
    refused = client.delete(f"{url}/{used['id']}", headers=BOB)
    assert refused.status_code == 409 and "prediction" in refused.json()["detail"]
    assert client.delete(f"{url}/{unused['id']}", headers=BOB).status_code == 404

    assert client.delete(f"/api/v1/projects/{project}", headers=BOB).status_code == 204
    assert client.get(url, headers=BOB).status_code == 404
    # A new project starts empty: nothing of the deleted one leaks into it.
    fresh = _project(client)
    assert client.get(f"/api/v1/projects/{fresh}/datasets", headers=BOB).json() == []
    assert client.get(f"/api/v1/projects/{fresh}/predictions", headers=BOB).json() == []


def test_predictions_survive_a_restart_and_tampering_is_detected(
    clean_db: str, tmp_path: Path
) -> None:
    with TestClient(create_app(make_settings(tmp_path / "a", clean_db))) as first:
        project = _project(first)
        dataset = _dataset(first, project)
        created = _predict(first, project, dataset["id"])
        prediction = created["predictions"][0]

    url = f"/api/v1/projects/{project}/predictions/{prediction['id']}"
    with TestClient(create_app(make_settings(tmp_path / "b", clean_db))) as second:
        detail = second.get(url, headers=BOB).json()
        assert detail["prediction"] == prediction and detail["intact"] is True
        assert detail["evaluation"] == created["evaluation"]

        engine = make_engine(clean_db)
        with engine.begin() as connection:
            connection.execute(text(
                "UPDATE predictions SET snapshot = jsonb_set(snapshot, "
                "'{central,stiffness,value}', '25.0') WHERE id = :id"
            ), {"id": prediction["id"]})
        engine.dispose()

        tampered = second.get(url, headers=BOB).json()
        assert tampered["intact"] is False
        refused = second.post(f"{url}/observations", headers=BOB,
                              json={"value": 25.0, "unit": "kPa"})
        assert refused.status_code == 409 and "altered" in refused.json()["detail"]
        assessment = second.get(
            f"/api/v1/projects/{project}/prediction-assessment", headers=BOB
        ).json()
        assert assessment["n_tampered_excluded"] == 1


def test_stored_predictions_are_listed_in_pages(client: TestClient) -> None:
    project = _project(client)
    dataset = _dataset(client, project)["id"]
    other = _dataset(client, project, name="second (synthetic)", output={
        "name": "stiffness", "unit": "kPa",
        "values": [v + 1.0 for v in _table()["output"]["values"]],
    })["id"]
    points = [{"concentration": 6.0 + i, "crosslinking_time": 60.0} for i in range(5)]
    _predict(client, project, dataset, query_points=points)
    _predict(client, project, other)
    url = f"/api/v1/projects/{project}/predictions"

    everything = client.get(url, headers=BOB)
    assert everything.headers["x-total-count"] == "6"
    ids = [p["id"] for p in everything.json()]
    assert len(set(ids)) == 6

    paged: list[str] = []
    for offset in (0, 2, 4, 6):
        page = client.get(url, headers=BOB, params={"limit": 2, "offset": offset})
        assert page.status_code == 200 and page.headers["x-total-count"] == "6"
        assert len(page.json()) == (2 if offset < 6 else 0)
        paged += [p["id"] for p in page.json()]
    assert paged == ids

    newest = client.get(url, headers=BOB, params={"limit": 4, "newest_first": True})
    assert [p["id"] for p in newest.json()] == ids[::-1][:4]

    one = client.get(url, headers=BOB, params={"dataset_id": other, "limit": 1})
    assert one.headers["x-total-count"] == "1" and one.json()[0]["id"] == ids[-1]

    for bad in ({"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert client.get(url, headers=BOB, params=bad).status_code == 422
    assert client.get(url, headers=CAROL, params={"limit": 2}).status_code == 404


def test_observations_of_a_prediction_are_returned_in_pages(client: TestClient) -> None:
    project = _project(client)
    dataset = _dataset(client, project)["id"]
    prediction = _predict(client, project, dataset)["predictions"][0]["id"]
    for i in range(5):
        assert _observe(client, project, prediction, value=20.0 + i, unit="kPa").status_code == 201
    url = f"/api/v1/projects/{project}/predictions/{prediction}"

    whole = client.get(url, headers=BOB).json()
    assert whole["n_observations"] == 5
    values = [o["comparison"]["observed"] for o in whole["observations"]]
    assert values == [20.0, 21.0, 22.0, 23.0, 24.0]

    page = client.get(url, headers=BOB, params={"limit": 2, "offset": 2}).json()
    assert page["n_observations"] == 5
    assert [o["comparison"]["observed"] for o in page["observations"]] == [22.0, 23.0]
    past = client.get(url, headers=BOB, params={"limit": 2, "offset": 10}).json()
    assert past["n_observations"] == 5 and past["observations"] == []
    assert client.get(url, headers=BOB, params={"limit": 0}).status_code == 422


GROUPS = [f"batch {chr(65 + i // 4)}" for i in range(40)]  # ten batches of four rows


def test_a_dataset_keeps_how_its_rows_are_related(client: TestClient) -> None:
    project = _project(client)
    url = f"/api/v1/projects/{project}/datasets"
    plain = _dataset(client, project)
    assert plain["row_relation"] == "independent" and plain["split_variable"] is None

    grouped = _dataset(client, project, groups=GROUPS)
    assert grouped["id"] != plain["id"] and grouped["content_sha256"] != plain["content_sha256"]
    assert grouped["row_relation"] == "grouped" and grouped["split_variable"] == "group"
    assert grouped["group_labels"] == [f"batch {chr(65 + i)}" for i in range(10)]
    assert [(v["name"], v["role"]) for v in grouped["variables"]][-1] == ("group", "metadata")
    assert _dataset(client, project, groups=GROUPS)["id"] == grouped["id"]  # stored once
    regrouped = _dataset(client, project, groups=[f"b{i // 5}" for i in range(40)])
    assert regrouped["id"] != grouped["id"]
    detail = client.get(f"{url}/{grouped['id']}", headers=BOB).json()
    assert detail["columns"]["group"] == [float(i // 4) for i in range(40)]

    ordered = _dataset(client, project, order=[float(40 - i) for i in range(40)])
    assert ordered["row_relation"] == "time_ordered" and ordered["split_variable"] == "time_order"
    assert ordered["group_labels"] is None

    for bad in ({"groups": GROUPS[:-1]}, {"order": [1.0] * 39},
                {"groups": GROUPS, "order": [float(i) for i in range(40)]}):
        assert client.post(url, headers=BOB, json={**_table(), **bad}).status_code == 422
    clash = _table()
    clash["inputs"][0]["name"] = "group"
    refused = client.post(url, headers=BOB, json={**clash, "groups": GROUPS})
    assert refused.status_code == 422 and "group" in refused.text


def test_predictions_from_a_dataset_use_its_row_relation(client: TestClient) -> None:
    project = _project(client)
    plain = _predict(client, project, _dataset(client, project)["id"])
    assert plain["report"]["data"]["split"]["kind"] == "random"

    grouped = _predict(client, project, _dataset(client, project, groups=GROUPS)["id"])
    split = grouped["report"]["data"]["split"]
    assert split["kind"] == "grouped" and split["n_groups"] == 10
    assert grouped["report"]["data"]["n_test"] == 12
    assert any("Whole groups" in text for text in grouped["predictions"][0]["limitations"])
    assert grouped["predictions"][0]["frozen_sha256"]

    newest_last = [float(i) for i in range(40)]
    ordered = _predict(client, project, _dataset(client, project, order=newest_last)["id"])
    assert ordered["report"]["data"]["split"]["kind"] == "time_ordered"

    few = _dataset(client, project, groups=[f"g{i % 3}" for i in range(40)])["id"]
    refused = client.post(
        f"/api/v1/projects/{project}/datasets/{few}/predictions", headers=BOB, json=QUERY
    )
    assert refused.status_code == 422 and "at least 5" in refused.text
