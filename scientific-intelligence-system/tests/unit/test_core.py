"""Units, audit log, router, agent registry and authenticator."""

from pathlib import Path

import pytest

from sis.agents.registry import INITIAL_AGENTS, default_registry
from sis.contracts import AuditEvent, ImplementationStatus
from sis.engines.mathematical.units import UnitError, scalar_to_si, to_si
from sis.governance.audit import AuditLog
from sis.orchestration.router import classify
from sis.security.auth import ApiKeyAuthenticator, AuthNotConfiguredError

# ---- units ----


def test_unit_conversion_to_si() -> None:
    assert to_si([1.0, 250.0], "mPa*s", "viscosity").tolist() == pytest.approx([0.001, 0.25])
    assert scalar_to_si(0.41, "mm", "length") == pytest.approx(4.1e-4)
    assert scalar_to_si(60.0, "uL/min", "flow_rate") == pytest.approx(1e-9)
    assert scalar_to_si(1.0, "g/cm^3", "density") == pytest.approx(1000.0)


def test_dimensional_inconsistency_is_detected() -> None:
    with pytest.raises(UnitError, match="dimensional inconsistency"):
        to_si([1.0], "Pa", "viscosity")


@pytest.mark.parametrize("unit", ["florps", "__import__('os')", "", "x" * 50])
def test_bad_unit_strings_are_rejected(unit: str) -> None:
    with pytest.raises(UnitError):
        to_si([1.0], unit, "length")


# ---- audit log ----


def _event(n: int) -> AuditEvent:
    return AuditEvent(actor_id="u", action=f"a{n}", resource_type="t", outcome="success")


def test_audit_chain_persists_and_verifies(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    first = log.record(_event(1))
    second = log.record(_event(2))
    assert first.prev_hash == "" and second.prev_hash == first.hash
    reopened = AuditLog(path)
    third = reopened.record(_event(3))
    assert third.prev_hash == second.hash
    assert reopened.verify() == (True, 3, None)


def test_audit_tampering_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    for n in range(3):
        log.record(_event(n))
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"a1"', '"forged"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert log.verify() == (False, 3, 1)


# ---- router ----


def test_router_activates_specialised_route_for_bioprinting() -> None:
    result = classify("Ajusta un modelo Herschel-Bulkley a la reologia de mi biotinta de GelMA")
    assert result.specialized_route
    assert {"rheology", "biomaterials", "bioprinting"} <= set(result.domains)
    assert result.task_type == "computational"
    assert "computational_analysis" in result.pipeline_steps


def test_router_does_not_bias_unrelated_questions() -> None:
    result = classify("What is the role of p53 in apoptosis?")
    assert not result.specialized_route and result.domains == {}
    assert result.task_type == "conceptual"
    for expensive in ("computational_analysis", "evidence_retrieval", "prediction_generation"):
        assert expensive not in result.pipeline_steps
    assert result.pipeline_steps[1] == "safety_screening"
    assert result.pipeline_steps[-1] == "audit_log"


# ---- agent registry ----


def test_registry_holds_six_declared_non_executable_agents() -> None:
    registry = default_registry()
    assert len(registry.list()) == 6 == len(INITIAL_AGENTS)
    for spec in registry.list():
        assert spec.status is ImplementationStatus.INTERFACE_ONLY
        assert spec.authorized_tools and spec.termination_conditions and spec.restrictions
        assert spec.budget.max_seconds > 0
    with pytest.raises(ValueError, match="already registered"):
        registry.register(INITIAL_AGENTS[0])


# ---- authenticator ----


def test_authenticator_fails_closed_and_validates_config() -> None:
    with pytest.raises(AuthNotConfiguredError):
        ApiKeyAuthenticator("").authenticate("anything")
    with pytest.raises(ValueError, match="at least 16"):
        ApiKeyAuthenticator("short:u:admin")
    with pytest.raises(ValueError, match="unknown role"):
        ApiKeyAuthenticator("0123456789abcdef:u:superuser")
    auth = ApiKeyAuthenticator("0123456789abcdef:u:researcher")
    assert auth.authenticate("0123456789abcdef") is not None
    assert auth.authenticate("0123456789abcdeX") is None
    assert auth.authenticate(None) is None
