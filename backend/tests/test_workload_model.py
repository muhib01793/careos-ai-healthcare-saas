from app.services.workload_model import MODEL_VERSION, model_report, predict_workload, train_synthetic_workload_model


def test_model_training_report_uses_held_out_synthetic_evaluation():
    model = train_synthetic_workload_model(seed=417, training_size=600, evaluation_size=150)
    assert model.evaluation["training_samples"] == 600
    assert model.evaluation["evaluation_samples"] == 150
    assert 0.5 <= model.evaluation["accuracy"] <= 1.0
    assert 0.0 <= model.evaluation["brier_score"] <= 1.0
    assert model_report()["model_version"] == MODEL_VERSION
    assert model_report()["clinical_decision_support"] is False


def test_workload_prediction_is_bounded_and_non_clinical():
    prediction = predict_workload(open_alerts=3, observations_24h=40, hour_utc=2, staff_available=False)
    assert 0.0 <= prediction["high_workload_probability"] <= 1.0
    assert prediction["synthetic_model"] is True
    assert prediction["clinical_decision_support"] is False
    assert prediction["clinician_review_required"] is True
