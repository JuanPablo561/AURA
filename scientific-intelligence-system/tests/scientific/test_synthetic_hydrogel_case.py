import pytest
from scripts.run_synthetic_hydrogel import run_case


def test_synthetic_hydrogel_case_runs_through_the_api() -> None:
    report = run_case()
    assert report["is_synthetic"] is True
    assert "Synthetic demonstration" in report["dataset_provenance"]
    assert len(report["dataset_sha256"]) == 64
    assert report["rows"] == {"n_rows": 64, "n_train": 48, "n_test": 16}
    assert report["split"]["kind"] == "grouped"
    assert report["split"]["n_test_groups"] == 2
    assert report["split"]["replicated_rows"] == 64
    assert report["split"]["test_rows_with_replicate_in_train"] == 0

    evaluated = {candidate["model"] for candidate in report["candidates"] if candidate["evaluated"]}
    assert evaluated == {"mean_baseline", "linear", "quadratic", "gaussian_process"}
    assert report["selected_model"] == "quadratic"
    held_out = report["held_out"]
    assert held_out["n"] == 16
    assert held_out["rmse"] == pytest.approx(0.29183, abs=0.001)
    assert held_out["mse"] == pytest.approx(held_out["rmse"] ** 2)
    assert held_out["rmse"] < held_out["baseline_rmse"]
    assert held_out["interval_coverage"] == 1.0

    assert report["extrapolation_probe"] == "extrapolation"
    assert report["frozen_prediction_intact"] is True
    assert report["synthetic_observations"] is True
    comparison = report["first_synthetic_comparison"]
    assert comparison["unit"] == "kPa"
    assert comparison["observed"] == pytest.approx(8.31043, abs=0.001)
    assert comparison["retrospective"] is False
    assessment = report["assessment"]
    assert assessment["n_predictions"] == 17
    assert assessment["n_compared"] == 16
    assert assessment["n_tampered_excluded"] == 0
    assert assessment["rmse"] == pytest.approx(0.46960, abs=0.001)
    assert assessment["interval_coverage"] == 0.75
    assert assessment["recalibration_suggested"] is True
