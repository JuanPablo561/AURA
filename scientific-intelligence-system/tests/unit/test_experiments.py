"""Assessment of stored predictions against observations, and unit conversion."""

from datetime import timedelta

import pytest

from sis.contracts import Prediction, PredictionKind, Provenance, Quantity, UncertaintyEstimate
from sis.contracts.base import UncertaintyKind, utcnow
from sis.engines.mathematical.units import UnitError, convert
from sis.services.experiments import DatasetInputError, assess, build_dataset, make_result


def _prediction(value: float = 10.0, half_width: float = 1.0) -> Prediction:
    return Prediction(
        project_id="p" * 32, question="q", kind=PredictionKind.QUANTITATIVE,
        output_variables=["y"], model_id="linear", model_version="0.1.0",
        dataset_ids=["d" * 32], central={"y": Quantity(value=value, unit="kPa")},
        uncertainty={"y": [UncertaintyEstimate(
            kind=UncertaintyKind.MODEL, method="prediction_interval",
            interval_lower=value - half_width, interval_upper=value + half_width,
            interval_level=0.95,
        )]},
        provenance=Provenance(source="test", created_by="t", is_synthetic=True),
    ).freeze()


def _results(observed: list[float]) -> tuple[list[Prediction], list]:  # type: ignore[type-arg]
    predictions = [_prediction() for _ in observed]
    results = [
        make_result(p, value=v, unit="kPa", observed_at=None, authorized_by="t")
        for p, v in zip(predictions, observed, strict=True)
    ]
    return predictions, results


def test_convert_between_compatible_units_and_refuse_the_rest() -> None:
    assert convert(20400.0, "Pa", "kPa") == pytest.approx(20.4)
    assert convert(1.5, "mm", "m") == pytest.approx(0.0015)
    assert convert(3.0, "% w/v", "% w/v") == 3.0  # an unknown label equals itself
    with pytest.raises(UnitError, match="dimensional inconsistency"):
        convert(1.0, "s", "kPa")
    with pytest.raises(UnitError, match="recognises"):
        convert(1.0, "% w/v", "kPa")


def test_few_observations_are_described_but_not_tested() -> None:
    predictions, results = _results([10.2, 9.9, 13.0])
    assessment = assess(predictions, results)
    assert assessment.n_compared == 3
    assert assessment.interval_coverage == pytest.approx(2 / 3)
    assert assessment.coverage_p_value is None and not assessment.recalibration_suggested
    assert "too few" in assessment.message


def test_intervals_that_miss_too_often_trigger_a_recalibration_flag() -> None:
    # 6 of 12 inside a nominal 95 % interval: binomial P(X <= 6) is about 1e-6.
    predictions, results = _results([10.0] * 6 + [15.0] * 6)
    assessment = assess(predictions, results)
    assert assessment.interval_coverage == 0.5 and assessment.nominal_coverage == 0.95
    assert assessment.coverage_p_value is not None and assessment.coverage_p_value < 1e-4
    assert assessment.recalibration_suggested and "needs revising" in assessment.message
    assert assessment.bias == pytest.approx(-2.5)


def test_honest_intervals_are_not_flagged() -> None:
    # 11 of 12 inside (92 %): compatible with a nominal 95 %.
    predictions, results = _results([10.3] * 11 + [15.0])
    assessment = assess(predictions, results)
    assert assessment.coverage_p_value is not None and assessment.coverage_p_value > 0.05
    assert not assessment.recalibration_suggested


def test_altered_predictions_and_backdated_observations_do_not_count() -> None:
    honest, altered = _prediction(), _prediction()
    altered = altered.model_copy(update={"central": {"y": Quantity(value=12.0, unit="kPa")}})
    assert not altered.is_intact()
    past = utcnow() - timedelta(days=1)
    results = [
        make_result(honest, value=10.1, unit="kPa", observed_at=None, authorized_by="t"),
        make_result(honest, value=10.1, unit="kPa", observed_at=past, authorized_by="t"),
        make_result(altered, value=12.0, unit="kPa", observed_at=None, authorized_by="t"),
    ]
    assessment = assess([honest, altered], results)
    assert assessment.n_compared == 1
    assert assessment.n_retrospective_excluded == 1 and assessment.n_tampered_excluded == 1


def test_dataset_description_carries_roles_hash_and_the_synthetic_label() -> None:
    dataset, columns = build_dataset(
        project_id="p" * 32, name="t", inputs=[("x", "mm", [1.0, 2.0, 3.0])],
        output=("y", "kPa", [2.0, 4.0, 6.0]), is_synthetic=True, license=None,
        created_by="t",
    )
    assert dataset.n_rows == 3 and dataset.provenance.is_synthetic
    assert [v.role for v in dataset.variables] == ["input", "output"]
    assert columns == {"x": [1.0, 2.0, 3.0], "y": [2.0, 4.0, 6.0]}
    same, _ = build_dataset(
        project_id="q" * 32, name="other name", inputs=[("x", "mm", [1.0, 2.0, 3.0])],
        output=("y", "kPa", [2.0, 4.0, 6.0]), is_synthetic=True, license=None,
        created_by="t",
    )
    changed, _ = build_dataset(
        project_id="p" * 32, name="t", inputs=[("x", "m", [1.0, 2.0, 3.0])],
        output=("y", "kPa", [2.0, 4.0, 6.0]), is_synthetic=True, license=None,
        created_by="t",
    )
    assert same.content_sha256 == dataset.content_sha256  # content, not name or project
    assert changed.content_sha256 != dataset.content_sha256  # a unit is part of the content
    with pytest.raises(DatasetInputError, match="same number"):
        build_dataset(
            project_id="p" * 32, name="t", inputs=[("x", "mm", [1.0, 2.0])],
            output=("y", "kPa", [2.0, 4.0, 6.0]), is_synthetic=True, license=None,
            created_by="t",
        )