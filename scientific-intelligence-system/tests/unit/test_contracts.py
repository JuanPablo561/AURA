import pytest
from pydantic import ValidationError

from sis.contracts import (
    PRIMARY_CONTRACTS,
    EpistemicClass,
    ExperimentalDataset,
    Prediction,
    PredictionKind,
    Provenance,
    Quantity,
    ResearchProject,
    ScientificClaim,
    ScientificDocument,
    UncertaintyEstimate,
    UncertaintyKind,
    VariableRole,
    VariableSpec,
)

PROV = Provenance(source="test", created_by="tester")


def test_all_22_primary_contracts_export_json_schema() -> None:
    assert len(PRIMARY_CONTRACTS) == 22
    for contract in PRIMARY_CONTRACTS:
        schema = contract.model_json_schema()
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False


def test_entities_carry_id_version_dates_and_provenance() -> None:
    project = ResearchProject(name="p", owner_id="u1", provenance=PROV)
    assert len(project.id) == 32 and project.version == 1 and project.schema_version == "1.0"
    assert project.created_at.tzinfo is not None
    assert project.can_access("u1") and not project.can_access("u2")


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ResearchProject(name="p", owner_id="u1", provenance=PROV, surprise=1)  # type: ignore[call-arg]


def test_fact_requires_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence"):
        ScientificClaim(
            text="x", epistemic_class=EpistemicClass.EVIDENCE_BACKED_FACT, provenance=PROV
        )
    ScientificClaim(text="x", epistemic_class=EpistemicClass.HYPOTHESIS, provenance=PROV)


def test_document_requires_verifiable_identifier() -> None:
    with pytest.raises(ValidationError, match="DOI"):
        ScientificDocument(title="t", source_connector="crossref", provenance=PROV)


def test_dataset_synthetic_flag_must_match_provenance() -> None:
    variables = [VariableSpec(name="c", unit="percent", role=VariableRole.INPUT)]
    with pytest.raises(ValidationError, match="is_synthetic"):
        ExperimentalDataset(
            project_id="p", name="d", variables=variables, n_rows=3, is_synthetic=True,
            content_sha256="0" * 64, provenance=PROV,
        )


def test_uncertainty_needs_method_and_complete_interval() -> None:
    with pytest.raises(ValidationError):
        UncertaintyEstimate(kind=UncertaintyKind.MODEL, method="", std=1.0)
    with pytest.raises(ValidationError, match="coverage level"):
        UncertaintyEstimate(
            kind=UncertaintyKind.MODEL, method="bootstrap", interval_lower=1, interval_upper=2
        )
    with pytest.raises(ValidationError, match="std or an interval"):
        UncertaintyEstimate(kind=UncertaintyKind.MODEL, method="bootstrap")


def _quantitative(**overrides: object) -> Prediction:
    base: dict[str, object] = dict(
        project_id="p", question="q", kind=PredictionKind.QUANTITATIVE,
        output_variables=["modulus"], model_id="m1", model_version="1",
        central={"modulus": Quantity(value=12.0, unit="kPa")}, provenance=PROV,
    )
    base.update(overrides)
    return Prediction(**base)  # type: ignore[arg-type]


def test_quantitative_prediction_must_name_model() -> None:
    with pytest.raises(ValidationError, match="model"):
        _quantitative(model_id=None)


def test_qualitative_prediction_cannot_carry_numbers() -> None:
    with pytest.raises(ValidationError, match="numeric"):
        Prediction(
            project_id="p", question="q", kind=PredictionKind.QUALITATIVE,
            output_variables=["modulus"], qualitative_statement="stiffer",
            central={"modulus": Quantity(value=1.0, unit="kPa")}, provenance=PROV,
        )


def test_frozen_prediction_detects_tampering() -> None:
    frozen = _quantitative().freeze()
    assert frozen.frozen_at is not None and frozen.is_intact()
    with pytest.raises(ValueError, match="already frozen"):
        frozen.freeze()
    tampered = frozen.model_copy(update={"central": {"modulus": Quantity(value=99.0, unit="kPa")}})
    assert not tampered.is_intact()
