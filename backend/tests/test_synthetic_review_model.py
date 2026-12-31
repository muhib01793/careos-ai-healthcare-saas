from app.services.synthetic_review_model import MODEL, MODEL_VERSION


def test_synthetic_review_model_reports_reproducible_held_out_metrics_and_limits():
    report = MODEL.report()
    assert report["model_version"] == MODEL_VERSION
    assert report["training_samples"] == 3200
    assert report["validation_samples"] == 800
    assert report["evaluation_samples"] == 800
    assert 0 < report["decision_threshold"] <= 0.5
    assert report["evaluation"]["roc_auc"] > 0.75
    assert 0 <= report["evaluation"]["brier_score"] <= 1
    assert 0 <= report["evaluation"]["recall"] <= 1
    assert report["synthetic"] is True
    assert report["clinical_decision_support"] is False
    assert any("not derived from clinical outcomes" in item for item in report["limitations"])


def test_synthetic_review_model_rejects_bad_feature_vectors():
    try:
        MODEL.predict_probability([60.0, 75.0])
    except ValueError as error:
        assert "invalid" in str(error).lower()
    else:
        raise AssertionError("Invalid feature vector was accepted")
