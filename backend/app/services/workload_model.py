"""Synthetic, non-clinical operations workload classifier for CareOS demos."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Sequence


MODEL_VERSION = "synthetic-workload-logistic-v1"
FEATURE_NAMES = ("open_alerts", "observations_24h", "hour_utc", "staff_available")


def _sigmoid(value: float) -> float:
    value = max(-35.0, min(35.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _synthetic_rows(seed: int, size: int) -> list[tuple[tuple[float, ...], int]]:
    rng = random.Random(seed)
    rows = []
    for _ in range(size):
        alerts = rng.randint(0, 15)
        observations = rng.randint(0, 600)
        hour = rng.randint(0, 23)
        staff_available = rng.randint(0, 1)
        overnight = int(hour < 6 or hour >= 22)
        generated_probability = _sigmoid(
            -1.15 + 0.28 * alerts + 0.0017 * observations + 0.78 * (1 - staff_available) + 0.42 * overnight
        )
        label = int(rng.random() < generated_probability)
        rows.append(((float(alerts), float(observations), float(hour), float(staff_available)), label))
    return rows


@dataclass(frozen=True)
class WorkloadModel:
    means: tuple[float, ...]
    scales: tuple[float, ...]
    weights: tuple[float, ...]
    bias: float
    evaluation: dict[str, float | int]

    def probability(self, features: Sequence[float]) -> float:
        normalized = [(value - mean) / scale for value, mean, scale in zip(features, self.means, self.scales)]
        return _sigmoid(self.bias + sum(weight * value for weight, value in zip(self.weights, normalized)))


def train_synthetic_workload_model(seed: int = 417, training_size: int = 1600, evaluation_size: int = 400) -> WorkloadModel:
    """Fit logistic regression on generated operations-only data and evaluate a held-out split."""
    if training_size < 100 or evaluation_size < 50:
        raise ValueError("synthetic train/evaluation sizes are too small")

    training = _synthetic_rows(seed, training_size)
    evaluation = _synthetic_rows(seed + 1, evaluation_size)
    feature_count = len(FEATURE_NAMES)
    means = tuple(sum(row[0][column] for row in training) / training_size for column in range(feature_count))
    scales = tuple(
        max(1e-9, math.sqrt(sum((row[0][column] - means[column]) ** 2 for row in training) / training_size))
        for column in range(feature_count)
    )
    normalized = [tuple((value - mean) / scale for value, mean, scale in zip(features, means, scales)) for features, _ in training]
    labels = [label for _, label in training]
    weights = [0.0] * feature_count
    bias = 0.0
    learning_rate = 0.12

    for _ in range(500):
        gradient_weights = [0.0] * feature_count
        gradient_bias = 0.0
        for features, label in zip(normalized, labels):
            error = _sigmoid(bias + sum(weight * value for weight, value in zip(weights, features))) - label
            gradient_bias += error
            for column, value in enumerate(features):
                gradient_weights[column] += error * value
        bias -= learning_rate * gradient_bias / training_size
        for column in range(feature_count):
            weights[column] -= learning_rate * (gradient_weights[column] / training_size + 0.01 * weights[column])

    provisional = WorkloadModel(means, scales, tuple(weights), bias, {})
    predicted = [provisional.probability(features) >= 0.5 for features, _ in evaluation]
    actual = [bool(label) for _, label in evaluation]
    true_positive = sum(p and a for p, a in zip(predicted, actual))
    false_positive = sum(p and not a for p, a in zip(predicted, actual))
    false_negative = sum(not p and a for p, a in zip(predicted, actual))
    accuracy = sum(p == a for p, a in zip(predicted, actual)) / evaluation_size
    precision = true_positive / max(1, true_positive + false_positive)
    recall = true_positive / max(1, true_positive + false_negative)
    brier = sum((provisional.probability(features) - label) ** 2 for features, label in evaluation) / evaluation_size
    metrics: dict[str, float | int] = {
        "training_samples": training_size,
        "evaluation_samples": evaluation_size,
        "accuracy": round(accuracy, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "brier_score": round(brier, 4),
    }
    return WorkloadModel(means, scales, tuple(weights), bias, metrics)


MODEL = train_synthetic_workload_model()


def model_report() -> dict[str, object]:
    return {
        "model_version": MODEL_VERSION,
        "model_type": "logistic_regression",
        "training_source": "deterministic generated operations-only synthetic dataset",
        "feature_names": list(FEATURE_NAMES),
        "evaluation": MODEL.evaluation,
        "synthetic": True,
        "clinical_decision_support": False,
        "limitations": [
            "This demo model is trained on generated labels and has not been validated on real operational data.",
            "It estimates simulated review workload only; it does not predict patient risk or recommend care.",
            "Do not use the output for diagnosis, treatment, triage, or patient-level decisions.",
        ],
    }


def predict_workload(open_alerts: int, observations_24h: int, hour_utc: int, staff_available: bool) -> dict[str, object]:
    features = (float(open_alerts), float(observations_24h), float(hour_utc), float(staff_available))
    probability = MODEL.probability(features)
    return {
        "model_version": MODEL_VERSION,
        "predicted_high_workload": probability >= 0.5,
        "high_workload_probability": round(probability, 4),
        "features": {
            "open_alerts": open_alerts,
            "observations_24h": observations_24h,
            "hour_utc": hour_utc,
            "staff_available": staff_available,
        },
        "synthetic_model": True,
        "clinical_decision_support": False,
        "clinician_review_required": True,
    }
