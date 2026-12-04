"""Run an offline API case for a wholly synthetic inert hydrogel dataset."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import numpy as np
from fastapi.testclient import TestClient
from numpy.typing import NDArray

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sis.api.app import create_app  # noqa: E402
from sis.core.config import Settings  # noqa: E402

SEED = 20261204
OBSERVATION_SEED = SEED + 1
GROUPS = 8
CONDITIONS_PER_GROUP = 4
REPEATS = 2
N_OBSERVATIONS = 16
INPUT_NAMES = ("network_index", "swelling_index")
OUTPUT_NAME = "elastic_modulus"
API_KEY = "local-only-synthetic-example-key"
SOURCE = (
    "Synthetic demonstration of an inert material. Arbitrarily chosen dimensionless "
    "descriptors and generated elastic modulus values. No measurements."
)


def modulus(points: NDArray[np.float64]) -> NDArray[np.float64]:
    """Arbitrary generating function for elastic modulus in kPa."""
    network, swelling = points.T
    return 4.0 + 18.0 * network**2 + 3.0 * (1 - swelling) + 2.0 * network * swelling


def training_table() -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    points = rng.uniform(0, 1, (GROUPS * CONDITIONS_PER_GROUP, len(INPUT_NAMES)))
    points = np.repeat(points, REPEATS, axis=0)
    group_shifts = np.repeat(rng.normal(0, 0.25, GROUPS), CONDITIONS_PER_GROUP * REPEATS)
    values = modulus(points) + group_shifts + rng.normal(0, 0.35, len(points))
    return {
        "name": "Inert hydrogel elastic modulus (synthetic)",
        "inputs": [
            {"name": name, "unit": "dimensionless", "values": column.tolist()}
            for name, column in zip(INPUT_NAMES, points.T, strict=True)
        ],
        "output": {"name": OUTPUT_NAME, "unit": "kPa", "values": values.tolist()},
        "groups": [
            f"synthetic-{group + 1}" for group in range(GROUPS)
            for _ in range(CONDITIONS_PER_GROUP * REPEATS)
        ],
        "is_synthetic": True,
        "notes": f"{SOURCE} Seed {SEED}.",
    }


def request_json(client: TestClient, method: str, url: str, **kwargs: Any) -> Any:
    response = client.request(method, url, **kwargs)
    response.raise_for_status()
    return response.json()


def refuse_network(request: httpx.Request) -> httpx.Response:
    raise RuntimeError(f"The synthetic case unexpectedly tried to consult {request.url.host}")


def run_case() -> dict[str, Any]:
    """Return a report without machine-specific IDs or timestamps."""
    rng = np.random.default_rng(OBSERVATION_SEED)
    check_points = rng.uniform(0.2, 0.8, (N_OBSERVATIONS, len(INPUT_NAMES)))
    query_points = [
        dict(zip(INPUT_NAMES, row, strict=True)) for row in check_points.tolist()
    ]
    query_points.append({"network_index": 1.5, "swelling_index": 0.5})

    with TemporaryDirectory(prefix="sis-synthetic-") as directory:
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            api_keys=f"{API_KEY}:synthetic-demo:researcher",
            database_url="",
            audit_log_path=Path(directory) / "audit.jsonl",
        )
        app = create_app(settings, http_transport=httpx.MockTransport(refuse_network))
        with TestClient(app, headers={"X-API-Key": API_KEY}) as client:
            project = request_json(client, "POST", "/api/v1/projects", json={
                "name": "Inert hydrogel (synthetic demo)", "description": SOURCE,
            })
            base = f"/api/v1/projects/{project['id']}"
            dataset = request_json(client, "POST", f"{base}/datasets", json=training_table())
            run = request_json(
                client, "POST", f"{base}/datasets/{dataset['id']}/predictions", json={
                    "query_points": query_points, "seed": SEED, "interval_level": 0.95,
                },
            )
            predictions, probe = run["predictions"][:-1], run["predictions"][-1]

            # Generate the comparison targets only after the API has frozen the predictions.
            simulated = (
                modulus(check_points) + rng.normal(0, 0.25, N_OBSERVATIONS)
                + rng.normal(0, 0.35, N_OBSERVATIONS)
            )
            synthetic_observations = True
            for prediction, value in zip(predictions, simulated, strict=True):
                response = request_json(
                    client, "POST", f"{base}/predictions/{prediction['id']}/observations",
                    json={"value": float(value) * 1000, "unit": "Pa"},
                )
                synthetic_observations &= response["result"]["provenance"]["is_synthetic"]

            first = predictions[0]
            stored = request_json(client, "GET", f"{base}/predictions/{first['id']}")
            assessment = request_json(client, "GET", f"{base}/prediction-assessment", params={
                "dataset_id": dataset["id"],
            })

    report = run["report"]
    return {
        "source": SOURCE,
        "is_synthetic": dataset["is_synthetic"],
        "dataset_provenance": dataset["provenance"]["method"],
        "dataset_sha256": dataset["content_sha256"],
        "seed": SEED,
        "observation_seed": OBSERVATION_SEED,
        "output_unit": report["data"]["output"]["unit"],
        "engine_version": report["engine_version"],
        "rows": {key: report["data"][key] for key in ("n_rows", "n_train", "n_test")},
        "split": report["data"]["split"],
        "candidates": report["candidates"],
        "selected_model": report["selected_model"],
        "selection_note": report["selection_note"],
        "held_out": report["test_metrics"],
        "validity_domain": report["validity_domain"],
        "limitations": report["limitations"],
        "extrapolation_probe": probe["extrapolation_risk"],
        "frozen_prediction_intact": stored["intact"] and stored["prediction"] == first,
        "first_synthetic_comparison": {
            key: value for key, value in stored["observations"][0]["comparison"].items()
            if key != "prediction_id"
        },
        "synthetic_observations": synthetic_observations,
        "assessment": assessment,
    }


if __name__ == "__main__":
    print(json.dumps(run_case(), indent=2, allow_nan=False))
