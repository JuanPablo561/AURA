"""Heat diffusion through the authenticated API and its published schema."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tests.conftest import ADMIN, BOB

PATH = "/api/v1/simulations/heat-diffusion"
SAMPLE = {
    "length": {"value": 10, "unit": "mm"},
    "diffusivity": {"value": 0.12, "unit": "mm^2/s"},
    "duration": {"value": 1, "unit": "min"},
    "initial_temperature": [36.85, 41.85, 26.85, 21.85],
    "temperature_unit": "degC",
    "snapshots": 3,
}


def test_heat_diffusion_endpoint_converts_units_and_audits(client: TestClient) -> None:
    assert client.post(PATH, json=SAMPLE).status_code == 401
    response = client.post(PATH, headers=BOB, json=SAMPLE)
    assert response.status_code == 200, response.text
    result = response.json()

    assert result["cell_width_m"] == pytest.approx(0.0025)
    assert result["diffusivity_m2_s"] == pytest.approx(1.2e-7)
    assert result["times_s"] == [0.0, 30.0, 60.0]
    np.testing.assert_allclose(result["temperature_k"][0], [310, 315, 300, 295])
    assert result["conservation_check"]["passed"]
    assert not result["physically_validated"]
    assert result["temperature_k"][-1] != result["temperature_k"][0]

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(event["action"] == "simulation.heat_diffusion" for event in events)


@pytest.mark.parametrize("invalid", [
    {"length": {"value": 10, "unit": "kg"}},
    {"duration": {"value": 0, "unit": "s"}},
    {"diffusivity": {"value": 1e10, "unit": "m^2/s"}},
    {"initial_temperature": [280.0] * 513},
    {"initial_temperature": [-300.0] * 4},
    {"snapshots": 102},
])
def test_heat_diffusion_endpoint_rejects_invalid_domain(client: TestClient, invalid: dict) -> None:
    assert client.post(PATH, headers=BOB, json={**SAMPLE, **invalid}).status_code == 422
