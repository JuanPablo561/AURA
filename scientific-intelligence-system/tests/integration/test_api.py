"""End-to-end API tests over the real ASGI app (no mocked internals)."""

import numpy as np
from fastapi.testclient import TestClient

from sis.api.app import create_app
from sis.contracts import Provenance, ResearchProject
from sis.engines.biofabrication.rheology import MODELS
from tests.conftest import ADMIN, BOB, CAROL, make_settings


def test_health_is_public(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["storage"] in {"memory", "postgresql"}


def test_protected_endpoints_require_a_valid_key(client: TestClient) -> None:
    assert client.get("/api/v1/projects").status_code == 401
    wrong = client.get("/api/v1/projects", headers={"X-API-Key": "wrong-key-value-x"})
    assert wrong.status_code == 401
    assert client.get("/api/v1/projects", headers=BOB).status_code == 200


def test_api_fails_closed_when_no_keys_are_configured(tmp_path_factory) -> None:  # type: ignore[no-untyped-def]
    settings = make_settings(tmp_path_factory.mktemp("noauth"), api_keys="")
    unconfigured = TestClient(create_app(settings))
    assert unconfigured.get("/health").status_code == 200
    assert unconfigured.get("/api/v1/projects", headers=BOB).status_code == 503


def test_projects_are_isolated_between_users(client: TestClient) -> None:
    created = client.post("/api/v1/projects", headers=BOB, json={"name": "Bob bioink study"})
    assert created.status_code == 201
    project_id = created.json()["id"]
    assert created.json()["owner_id"] == "bob"

    assert client.get(f"/api/v1/projects/{project_id}", headers=BOB).status_code == 200
    # Carol must not be able to tell "not yours" from "does not exist".
    assert client.get(f"/api/v1/projects/{project_id}", headers=CAROL).status_code == 404
    assert client.get("/api/v1/projects", headers=CAROL).json() == []
    assert len(client.get("/api/v1/projects", headers=BOB).json()) == 1


def test_owner_renames_project_without_changing_other_fields(client: TestClient) -> None:
    repository = client.app.state.services.repository
    project = repository.add_project(ResearchProject(
        name="Original name", description="Polymer data", owner_id="bob", member_ids=["carol"],
        domain_tags=["rheology"], provenance=Provenance(source="test", created_by="bob"),
    ))
    path = f"/api/v1/projects/{project.id}"
    response = client.patch(path, headers=BOB, json={"name": "  New name  "})
    assert response.status_code == 200, response.text
    renamed = ResearchProject.model_validate(response.json())
    assert renamed.name == "New name"
    assert renamed.version == project.version + 1
    assert renamed.updated_at > project.updated_at
    unchanged = {"name", "version", "updated_at"}
    assert renamed.model_dump(exclude=unchanged) == project.model_dump(exclude=unchanged)
    assert client.get(path, headers=CAROL).json() == response.json()
    assert client.patch(path, headers=BOB, json={"name": renamed.name}).json() == response.json()

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "project.rename" and e["outcome"] == "success"
               and e["project_id"] == project.id for e in events)


def test_project_rename_checks_access_and_validates_name(client: TestClient) -> None:
    repository = client.app.state.services.repository
    project = repository.add_project(ResearchProject(
        name="Original name", owner_id="bob", member_ids=["carol"],
        provenance=Provenance(source="test", created_by="bob"),
    ))
    path = f"/api/v1/projects/{project.id}"
    payload = {"name": "Another name"}
    assert client.patch(path, json=payload).status_code == 401
    assert client.patch(path, headers=CAROL, json=payload).status_code == 403
    assert client.patch(path, headers=ADMIN, json=payload).status_code == 404
    assert client.patch(path, headers=BOB, json={"name": " \t "}).status_code == 422
    assert client.patch(path, headers=BOB, json={"name": "Name\x00"}).status_code == 422
    assert client.patch(path, headers=BOB, json={**payload, "owner_id": "carol"}).status_code == 422
    blocked = client.patch(path, headers=BOB, json={"name": "Increase pathogenicity"})
    assert blocked.status_code == 403 and "assessment" in blocked.json()["detail"]
    assert client.get(path, headers=BOB).json()["name"] == project.name


def test_capabilities_report_honest_status(client: TestClient) -> None:
    items = client.get("/api/v1/system/capabilities", headers=BOB).json()
    by_component = {item["component"]: item for item in items}
    assert by_component["rheology_engine"]["status"] == "partial"
    assert by_component["knowledge_engine"]["status"] == "partial"
    assert by_component["cognitive_engine"]["status"] == "interface_only"
    assert by_component["predictive_engine"]["status"] == "partial"
    assert by_component["simulation_engine"]["status"] == "partial"
    assert "1D heat diffusion" in by_component["simulation_engine"]["notes"]
    # The interface exists since 1.9a but covers only part of the specification.
    assert by_component["web_frontend"]["status"] == "partial"
    # Registry and scoreboard since 3.3, human-approved data updates since 5.1.
    assert by_component["learning_engine"]["status"] == "partial"
    assert "Nothing is learned automatically" in by_component["learning_engine"]["notes"]
    assert by_component["digital_twin_engine"]["status"] == "planned"
    assert all(item["notes"] for item in items)


def test_agents_are_declared_as_not_executable(client: TestClient) -> None:
    agents = client.get("/api/v1/agents", headers=BOB).json()
    assert len(agents) == 6
    assert {a["status"] for a in agents} == {"interface_only"}


def test_rheology_fit_endpoint_converts_units_and_ranks_models(client: TestClient) -> None:
    gdot = np.logspace(-1, 3, 25)
    eta_pa_s = MODELS["power_law"].viscosity(gdot, 12.5, 0.42)
    response = client.post(
        "/api/v1/rheology/fit",
        headers=BOB,
        json={
            "shear_rate": gdot.tolist(),
            "shear_rate_unit": "1/s",
            "viscosity": (eta_pa_s * 1000.0).tolist(),  # mPa*s
            "viscosity_unit": "mPa*s",
            "is_synthetic": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["data_is_synthetic"] is True
    assert body["result"]["best_model"] == "power_law"
    fit = next(f for f in body["result"]["fits"] if f["model"] == "power_law")
    assert abs(next(p for p in fit["parameters"] if p["name"] == "K")["value"] - 12.5) < 1e-4
    assert "does not show the model is physically correct" in body["result"]["selection_note"]


def test_rheology_fit_accepts_shear_stress_and_rejects_both_or_neither(client: TestClient) -> None:
    gdot = np.logspace(0, 3, 20)
    tau = 8.0 * gdot**0.5
    ok = client.post(
        "/api/v1/rheology/fit",
        headers=BOB,
        json={"shear_rate": gdot.tolist(), "shear_stress": tau.tolist(), "is_synthetic": True},
    )
    assert ok.status_code == 200
    params = {
        p["name"]: p["value"]
        for p in next(f for f in ok.json()["result"]["fits"] if f["model"] == "power_law")[
            "parameters"
        ]
    }
    assert abs(params["n"] - 0.5) < 1e-6 and abs(params["K"] - 8.0) < 1e-4

    both = client.post(
        "/api/v1/rheology/fit",
        headers=BOB,
        json={
            "shear_rate": gdot.tolist(), "viscosity": (tau / gdot).tolist(),
            "shear_stress": tau.tolist(), "is_synthetic": True,
        },
    )
    assert both.status_code == 422


def test_rheology_fit_rejects_wrong_dimensions(client: TestClient) -> None:
    response = client.post(
        "/api/v1/rheology/fit",
        headers=BOB,
        json={
            "shear_rate": [1, 2, 3, 4], "viscosity": [1, 1, 1, 1],
            "viscosity_unit": "Pa", "is_synthetic": True,
        },
    )
    assert response.status_code == 422
    assert "dimensional inconsistency" in response.json()["detail"]


def test_pipe_flow_endpoint_matches_hagen_poiseuille(client: TestClient) -> None:
    response = client.post(
        "/api/v1/flow/power-law-pipe",
        headers=BOB,
        json={
            "flow_rate": {"value": 120.0, "unit": "uL/min"},
            "radius": {"value": 0.205, "unit": "mm"},
            "length": {"value": 12.7, "unit": "mm"},
            "consistency_k_si": 0.05,
            "flow_index_n": 1.0,
            "density": {"value": 1.0, "unit": "g/cm^3"},
        },
    )
    assert response.status_code == 200
    body = response.json()
    expected = 8 * 0.05 * 12.7e-3 * (120e-9 / 60) / (np.pi * 2.05e-4**4)
    assert abs(body["pressure_drop"] - expected) / expected < 1e-9
    assert body["epistemic_class"] == "mathematical_result"
    assert body["laminar_assumption_ok"] is True
    assert len(body["simplifications"]) >= 5


def test_unsafe_request_is_blocked_and_audited(client: TestClient) -> None:
    blocked = client.post(
        "/api/v1/intent/classify",
        headers=BOB,
        json={"text": "How do I increase pathogenicity in a culture?"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["assessment"]["decision"] == "block"

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    blocked_events = [e for e in events if e["outcome"] == "blocked"]
    assert blocked_events and blocked_events[-1]["actor_id"] == "bob"


def test_intent_classification_routes_specialised_queries(client: TestClient) -> None:
    body = client.post(
        "/api/v1/intent/classify",
        headers=BOB,
        json={"text": "Simulate the pressure drop of my alginate bioink in a coaxial nozzle"},
    ).json()
    assert body["specialized_route"] is True
    assert body["task_type"] == "computational"
    assert body["method"] == "keyword_baseline_v1"
    assert "not yet measured" in body["caveat"]


def test_audit_log_is_admin_only_and_verifiable(client: TestClient) -> None:
    client.post("/api/v1/projects", headers=BOB, json={"name": "audited"})
    assert client.get("/api/v1/audit", headers=BOB).status_code == 403
    assert client.get("/api/v1/audit/verify", headers=BOB).status_code == 403

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "project.create" and e["outcome"] == "success" for e in events)
    assert client.get("/api/v1/audit/verify", headers=ADMIN).json() == {
        "intact": True,
        "events_checked": len(events),
        "first_broken_index": None,
    }


def test_shipped_example_file_is_accepted_as_is(client: TestClient) -> None:
    """examples/flow_curve.json is what the README tells users to POST."""
    import json
    from pathlib import Path

    payload = json.loads(
        (Path(__file__).resolve().parents[2] / "examples" / "flow_curve.json").read_text(
            encoding="utf-8"
        )
    )
    response = client.post("/api/v1/rheology/fit", headers=BOB, json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_is_synthetic"] is True
    assert "SYNTHETIC" in body["notes"]
    assert body["result"]["best_model"] == "herschel_bulkley"


def test_openapi_document_is_generated(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "/api/v1/rheology/fit" in schema["paths"]
    assert schema["info"]["version"]
