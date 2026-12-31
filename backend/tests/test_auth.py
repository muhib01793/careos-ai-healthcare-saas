from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.models import Membership, User
from app.main import app

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def test_database():
    Base.metadata.create_all(engine)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_cors_allows_workspace_mutation_preflight(method, origin):
    response = client.options(
        "/api/v1/workspace/members/00000000-0000-0000-0000-000000000000",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization,content-type,x-organization-id",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert method in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "x-organization-id" in allowed_headers
    assert "authorization" in allowed_headers


def test_readiness_checks_database_connection():
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "connected"}


def test_readiness_returns_sanitized_unavailable_response():
    class UnavailableDatabase:
        def execute(self, statement):
            raise OperationalError("SELECT 1", {}, RuntimeError("private connection detail"))

    def unavailable_db():
        yield UnavailableDatabase()

    app.dependency_overrides[get_db] = unavailable_db
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    assert "private connection detail" not in response.text


def test_me_requires_bearer_token():
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_register_login_and_get_current_user():
    payload = {"email": "clinician@example.com", "password": "a-long-development-password"}
    created = client.post("/api/v1/auth/register", json=payload)
    assert created.status_code == 201
    assert "password" not in created.json()

    token_response = client.post("/api/v1/auth/login", json=payload)
    assert token_response.status_code == 200
    token = token_response.json()["access_token"]
    current = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert current.status_code == 200
    assert current.json()["email"] == payload["email"]


def test_duplicate_registration_and_wrong_password_are_rejected():
    payload = {"email": "same@example.com", "password": "a-long-development-password"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    assert client.post("/api/v1/auth/register", json=payload).status_code == 409
    wrong = {"email": payload["email"], "password": "incorrect-password-123"}
    assert client.post("/api/v1/auth/login", json=wrong).status_code == 401


def register_and_token(email: str):
    credentials = {"email": email, "password": "a-long-development-password"}
    assert client.post("/api/v1/auth/register", json=credentials).status_code == 201
    token = client.post("/api/v1/auth/login", json=credentials).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_tenants_cannot_read_each_others_patients():
    one = register_and_token("one@example.com")
    two = register_and_token("two@example.com")
    created = client.post("/api/v1/patients", headers=one, json={
        "external_id": "SYN-001", "first_name": "Avery", "last_name": "Example", "birth_year": 1980,
    })
    assert created.status_code == 201
    assert created.json()["is_synthetic"] is True
    assert len(client.get("/api/v1/patients", headers=one).json()) == 1
    assert client.get("/api/v1/patients", headers=two).json() == []
    assert client.get(f"/api/v1/patients/{created.json()['id']}", headers=two).status_code == 404
    assert client.get("/api/v1/analytics/summary", headers=two).json()["patients"] == 0


def test_patient_updates_are_tenant_scoped_and_audited():
    headers = register_and_token("patientupdate@example.com")
    created = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-UPD", "first_name": "Jamie", "last_name": "Sample",
    }).json()
    updated = client.patch(f"/api/v1/patients/{created['id']}", headers=headers, json={"status": "inactive"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "inactive"
    events = client.get("/api/v1/audit/events", headers=headers).json()
    assert {event["action"] for event in events} == {"patient.updated", "patient.created"}


def test_patient_role_boundary_and_rpm_patient_scope():
    headers = register_and_token("clinician2@example.com")
    patient = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-002", "first_name": "Robin", "last_name": "Example",
    }).json()
    observation = client.post("/api/v1/rpm/observations", headers=headers, json={
        "patient_id": patient["id"], "kind": "blood_pressure_systolic", "value": 121, "unit": "mmHg",
    })
    assert observation.status_code == 201
    assert observation.json()["source"] == "simulated"
    assert len(client.get("/api/v1/rpm/observations", headers=headers).json()) == 1
    assert client.get("/api/v1/voice/status", headers=headers).json()["available"] is False
    assert client.get("/api/v1/billing/summary", headers=headers).json()["simulated"] is True


def test_viewer_cannot_create_patient():
    headers = register_and_token("viewer@example.com")
    db = TestSession()
    membership = db.scalar(select(Membership))
    assert membership is not None
    membership.role = "viewer"
    db.commit()
    db.close()
    response = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-VIEW", "first_name": "Casey", "last_name": "Viewer",
    })
    assert response.status_code == 403


def test_rpm_threshold_generates_tenant_scoped_acknowledgeable_alert():
    headers = register_and_token("alerts@example.com")
    patient = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-ALERT", "first_name": "Taylor", "last_name": "Example",
    }).json()
    rule = client.post("/api/v1/rpm/thresholds", headers=headers, json={
        "kind": "heart_rate", "operator": "gt", "threshold": 100, "unit": "bpm",
    })
    assert rule.status_code == 201
    device = client.post("/api/v1/rpm/devices", headers=headers, json={
        "patient_id": patient["id"], "device_key": "SIM-HEART-1", "device_type": "heart_rate_monitor",
    })
    assert device.status_code == 201
    assert device.json()["simulated"] is True
    observation = client.post("/api/v1/rpm/observations", headers=headers, json={
        "patient_id": patient["id"], "kind": "heart_rate", "value": 112, "unit": "bpm",
    })
    assert observation.status_code == 201
    alerts = client.get("/api/v1/rpm/alerts", headers=headers).json()
    assert len(alerts) == 1
    priorities = client.get("/api/v1/analytics/monitoring-priorities", headers=headers).json()
    assert priorities["clinical_decision_support"] is False
    assert priorities["review_items"][0]["open_alerts"] == 1
    acknowledged = client.post(f"/api/v1/rpm/alerts/{alerts[0]['id']}/acknowledge", headers=headers)
    assert acknowledged.json()["status"] == "acknowledged"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_rpm_rejects_non_finite_measurements_and_thresholds(value):
    headers = register_and_token(f"rpm-numeric-{value.replace('-', 'minus')}@example.com")
    patient = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-NUMERIC", "first_name": "Riley", "last_name": "Sample",
    }).json()
    json_headers = {**headers, "Content-Type": "application/json"}
    observation = client.post(
        "/api/v1/rpm/observations",
        headers=json_headers,
        content=f'{{"patient_id":"{patient["id"]}","kind":"heart_rate","value":{value},"unit":"bpm"}}',
    )
    threshold = client.post(
        "/api/v1/rpm/thresholds",
        headers=json_headers,
        content=f'{{"kind":"heart_rate","operator":"gt","threshold":{value},"unit":"bpm"}}',
    )
    assert observation.status_code == 422
    assert threshold.status_code == 422
    assert all("input" not in error for error in observation.json()["detail"])
    assert all("input" not in error for error in threshold.json()["detail"])


def test_workload_forecast_uses_current_tenant_aggregates():
    one = register_and_token("forecast-one@example.com")
    two = register_and_token("forecast-two@example.com")
    patient = client.post("/api/v1/patients", headers=one, json={
        "external_id": "SYN-FORECAST", "first_name": "Morgan", "last_name": "Sample",
    }).json()
    client.post("/api/v1/rpm/thresholds", headers=one, json={
        "kind": "heart_rate", "operator": "gt", "threshold": 100, "unit": "bpm",
    })
    client.post("/api/v1/rpm/observations", headers=one, json={
        "patient_id": patient["id"], "kind": "heart_rate", "value": 120, "unit": "bpm",
    })

    model = client.get("/api/v1/analytics/workload-model", headers=one)
    first_forecast = client.post("/api/v1/analytics/workload-forecast", headers=one, json={"staff_available": False})
    second_forecast = client.post("/api/v1/analytics/workload-forecast", headers=two, json={"staff_available": False})

    assert model.status_code == 200
    assert model.json()["model_type"] == "logistic_regression"
    assert model.json()["evaluation"]["evaluation_samples"] == 400
    assert first_forecast.status_code == 200
    assert first_forecast.json()["features"]["open_alerts"] == 1
    assert first_forecast.json()["features"]["observations_24h"] == 1
    assert first_forecast.json()["clinical_decision_support"] is False
    assert second_forecast.json()["features"]["open_alerts"] == 0
    assert second_forecast.json()["features"]["observations_24h"] == 0


def test_workload_forecast_rejects_invalid_staffing_input():
    headers = register_and_token("forecast-invalid@example.com")
    response = client.post("/api/v1/analytics/workload-forecast", headers=headers, json={"staff_available": "unknown"})
    assert response.status_code == 422


def test_synthetic_review_priority_uses_only_tenant_synthetic_observations():
    from app.services.synthetic_review_model import MODEL_VERSION

    owner = register_and_token("synthetic-review-owner@example.com")
    other = register_and_token("synthetic-review-other@example.com")
    viewer = register_and_token("synthetic-review-viewer@example.com")
    assert client.post("/api/v1/workspace/members", headers=owner, json={
        "email": "synthetic-review-viewer@example.com", "role": "viewer",
    }).status_code == 201
    patient = client.post("/api/v1/patients", headers=owner, json={
        "external_id": "SYN-REVIEW-1", "first_name": "Robin", "last_name": "Sample", "birth_year": 1980,
    }).json()
    report = client.get("/api/v1/analytics/synthetic-review-model", headers=owner)
    assert report.status_code == 200
    assert report.json()["model_version"] == MODEL_VERSION
    assert report.json()["clinical_decision_support"] is False
    assert client.post(f"/api/v1/analytics/synthetic-review-priority/{patient['id']}", headers=owner).status_code == 422
    for kind, value, unit in (("heart_rate", 92, "bpm"), ("spo2", 96, "%"), ("systolic_bp", 118, "mmHg")):
        assert client.post("/api/v1/rpm/observations", headers=owner, json={
            "patient_id": patient["id"], "kind": kind, "value": value, "unit": unit,
        }).status_code == 201
    prediction = client.post(f"/api/v1/analytics/synthetic-review-priority/{patient['id']}", headers=owner)
    assert prediction.status_code == 200
    assert prediction.json()["model_version"] == MODEL_VERSION
    assert prediction.json()["synthetic_model"] is True
    assert prediction.json()["clinical_decision_support"] is False
    assert prediction.json()["clinician_review_required"] is True
    assert 0 <= prediction.json()["synthetic_label_probability"] <= 1
    assert client.post(f"/api/v1/analytics/synthetic-review-priority/{patient['id']}", headers=other).status_code == 404
    owner_workspace_id = client.get("/api/v1/workspaces", headers=owner).json()[0]["id"]
    assert client.post(f"/api/v1/analytics/synthetic-review-priority/{patient['id']}", headers={
        **viewer, "X-Organization-ID": owner_workspace_id,
    }).status_code == 403


def test_knowledge_retrieval_cites_only_current_tenant_documents():
    one = register_and_token("knowledge1@example.com")
    two = register_and_token("knowledge2@example.com")
    viewer = register_and_token("knowledgeviewer@example.com")
    viewer_db = TestSession()
    viewer_membership = viewer_db.scalar(select(Membership).join(User).where(User.email == "knowledgeviewer@example.com"))
    assert viewer_membership is not None
    viewer_membership.role = "viewer"
    viewer_db.commit()
    viewer_db.close()
    added = client.post("/api/v1/knowledge/documents", headers=one, json={
        "title": "Synthetic onboarding guide", "source_label": "Development handbook",
        "content": "Synthetic patient enrollment review is performed by the care team.",
    })
    assert added.status_code == 201
    result = client.post("/api/v1/assistant/query", headers=one, json={"question": "How is synthetic patient enrollment reviewed?"}).json()
    assert len(result["citations"]) == 1
    assert result["retrieval"] == "tenant_scoped_bm25_extracts"
    assert result["citations"][0]["score"] > 0
    assert result["review_required"] is True
    other = client.post("/api/v1/assistant/query", headers=two, json={"question": "How is synthetic patient enrollment reviewed?"}).json()
    assert other["citations"] == []
    assert other["clinical_guidance"] is False

    draft = client.post("/api/v1/assistant/note-draft", headers=one, json={
        "question": "How is synthetic patient enrollment reviewed?",
    }).json()
    assert draft["status"] == "draft_pending_clinician_review"
    assert draft["provider"] == "local_extractive"
    assert draft["simulated"] is True
    assert draft["review_required"] is True
    assert draft["clinical_guidance"] is False
    assert "Synthetic patient enrollment review" in draft["draft"]
    assert client.post("/api/v1/assistant/note-draft", headers=viewer, json={
        "question": "How is synthetic patient enrollment reviewed?",
    }).status_code == 403
    other_draft = client.post("/api/v1/assistant/note-draft", headers=two, json={
        "question": "How is synthetic patient enrollment reviewed?",
    }).json()
    assert other_draft["citations"] == []
    assert other_draft["draft"] == ""

    document_id = added.json()["id"]
    assert client.patch(f"/api/v1/knowledge/documents/{document_id}", headers=two, json={"title": "Cross-tenant"}).status_code == 404
    assert client.delete(f"/api/v1/knowledge/documents/{document_id}", headers=two).status_code == 404
    updated = client.patch(f"/api/v1/knowledge/documents/{document_id}", headers=one, json={"title": "Updated synthetic guide"})
    assert updated.status_code == 200
    assert updated.json()["title"] == "Updated synthetic guide"
    assert client.delete(f"/api/v1/knowledge/documents/{document_id}", headers=one).status_code == 204
    assert client.get("/api/v1/knowledge/documents", headers=one).json() == []


def test_assistant_provider_failure_is_sanitized_and_audited(monkeypatch):
    from app.services.clinical_assistant import AssistantProviderError

    headers = register_and_token("assistant-provider-failure@example.com")
    added = client.post("/api/v1/knowledge/documents", headers=headers, json={
        "title": "Synthetic provider failure source", "source_label": "Test handbook",
        "content": "Synthetic follow-up work is reviewed by the care team.",
    })
    assert added.status_code == 201

    class BrokenProvider:
        name = "openai_compatible"
        simulated = False

        def draft(self, _question, _citations):
            raise AssistantProviderError("upstream secret and response payload")

    monkeypatch.setattr("app.api.routes.platform.assistant_provider", lambda: BrokenProvider())
    response = client.post("/api/v1/assistant/note-draft", headers=headers, json={
        "question": "How is synthetic follow-up work reviewed?",
    })
    assert response.status_code == 503
    assert response.json()["detail"] == "Configured language model is unavailable; retry later"
    assert "upstream secret" not in response.text
    audit = client.get("/api/v1/audit/events", headers=headers).json()
    failure = next(item for item in audit if item["action"] == "assistant.draft.provider_failed")
    assert "response payload" not in failure["details"]


def test_voice_billing_ehr_and_patient_portal_workflows_are_explicitly_simulated():
    headers = register_and_token("workflow@example.com")
    patient = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-WF", "first_name": "Morgan", "last_name": "Example",
    }).json()
    session = client.post("/api/v1/voice/sessions", headers=headers, json={
        "patient_id": patient["id"], "purpose": "check_in",
    })
    assert session.status_code == 201
    assert session.json()["status"] == "simulated_queued"
    assert session.json()["external_call_placed"] is False
    session_id = session.json()["id"]
    event = client.post(f"/api/v1/voice/sessions/{session_id}/events", headers=headers, json={
        "speaker": "patient", "content": "Synthetic response: sample patient requests a follow-up reminder.",
    })
    assert event.status_code == 201
    history = client.get(f"/api/v1/voice/sessions/{session_id}/events", headers=headers)
    assert len(history.json()) == 2
    assert all(item["simulated"] is True for item in history.json())
    moved = client.post(f"/api/v1/voice/sessions/{session_id}/transition", headers=headers, json={
        "status": "simulated_in_progress",
    })
    assert moved.status_code == 200
    completed = client.post(f"/api/v1/voice/sessions/{session_id}/transition", headers=headers, json={
        "status": "simulated_completed",
    })
    assert completed.status_code == 200
    assert completed.json()["external_call_placed"] is False
    assert client.post(f"/api/v1/voice/sessions/{session_id}/events", headers=headers, json={
        "speaker": "agent", "content": "Synthetic terminal event.",
    }).status_code == 409
    invoice = client.post("/api/v1/billing/entries", headers=headers, json={
        "description": "Synthetic monthly usage", "amount_cents": 1299, "period": "2026-12",
    })
    assert invoice.status_code == 201
    assert invoice.json()["simulated"] is True
    mapping = client.post("/api/v1/ehr/mappings", headers=headers, json={
        "resource_type": "Patient", "local_id": patient["id"], "external_id": "FHIR-DEMO-1",
    })
    assert mapping.status_code == 201
    assert mapping.json()["status"] == "simulated"
    linked = client.post("/api/v1/portal/access", headers=headers, json={
        "patient_id": patient["id"], "user_email": "workflow@example.com",
    })
    assert linked.status_code == 201
    portal = client.get("/api/v1/portal/me", headers=headers)
    assert portal.status_code == 200
    assert portal.json()["patient"]["id"] == patient["id"]


def test_voice_history_and_state_are_tenant_scoped():
    one = register_and_token("voice-one@example.com")
    two = register_and_token("voice-two@example.com")
    session = client.post("/api/v1/voice/sessions", headers=one, json={"purpose": "check_in"}).json()
    session_id = session["id"]
    assert client.get(f"/api/v1/voice/sessions/{session_id}/events", headers=two).status_code == 404
    assert client.post(f"/api/v1/voice/sessions/{session_id}/transition", headers=two, json={
        "status": "simulated_cancelled",
    }).status_code == 404


def test_simulated_invoice_lifecycle_is_audited_and_tenant_scoped():
    admin = register_and_token("invoice-admin@example.com")
    other = register_and_token("invoice-other@example.com")
    invoice = client.post("/api/v1/billing/entries", headers=admin, json={
        "description": "Synthetic test invoice", "amount_cents": 2450, "period": "2026-12",
    })
    assert invoice.status_code == 201
    invoice_id = invoice.json()["id"]
    assert invoice.json()["status"] == "simulated_draft"
    assert invoice.json()["external_payment_enabled"] is False
    assert client.patch(f"/api/v1/billing/entries/{invoice_id}", headers=other, json={
        "status": "simulated_issued",
    }).status_code == 404
    issued = client.patch(f"/api/v1/billing/entries/{invoice_id}", headers=admin, json={"status": "simulated_issued"})
    assert issued.status_code == 200
    assert client.get("/api/v1/billing/summary", headers=admin).json()["balance_due_cents"] == 2450
    voided = client.patch(f"/api/v1/billing/entries/{invoice_id}", headers=admin, json={"status": "simulated_void"})
    assert voided.status_code == 200
    assert client.get("/api/v1/billing/summary", headers=admin).json()["balance_due_cents"] == 0
    assert client.patch(f"/api/v1/billing/entries/{invoice_id}", headers=admin, json={"status": "simulated_issued"}).status_code == 409
    assert client.get("/api/v1/billing/summary", headers=admin).json()["external_payment_enabled"] is False


def test_ehr_adapter_preview_is_synthetic_tenant_scoped_and_read_only():
    one = register_and_token("ehr-preview-one@example.com")
    two = register_and_token("ehr-preview-two@example.com")
    patient = client.post("/api/v1/patients", headers=one, json={
        "external_id": "SYN-EHR-PREVIEW", "first_name": "Casey", "last_name": "Example", "birth_year": 1988,
    }).json()
    client.post("/api/v1/rpm/observations", headers=one, json={
        "patient_id": patient["id"], "kind": "heart_rate", "value": 74, "unit": "bpm",
    })
    preview = client.get(f"/api/v1/ehr/patients/{patient['id']}/export-preview", headers=one)
    assert preview.status_code == 200
    assert preview.json()["resourceType"] == "Bundle"
    assert preview.json()["synthetic"] is True
    assert preview.json()["external_sync_enabled"] is False
    resources = [entry["resource"] for entry in preview.json()["entry"]]
    assert {resource["resourceType"] for resource in resources} == {"Patient", "Observation"}
    assert client.get(f"/api/v1/ehr/patients/{patient['id']}/export-preview", headers=two).status_code == 404

    imported = client.post("/api/v1/ehr/import-preview", headers=one, json={
        "resource": {"resourceType": "Patient", "id": "FHIR-SYN-100", "name": [{"family": "Example"}]},
    })
    assert imported.status_code == 200
    assert imported.json()["accepted_for_mapping_preview"] is True
    assert imported.json()["persisted"] is False
    assert imported.json()["external_sync_enabled"] is False
    invalid = client.post("/api/v1/ehr/import-preview", headers=one, json={
        "resource": {"resourceType": "Observation", "id": "FHIR-OBS-1"},
    })
    assert invalid.json()["accepted_for_mapping_preview"] is False
    oversized = client.post("/api/v1/ehr/import-preview", headers=one, json={
        "resource": {"resourceType": "Patient", "id": "FHIR-SYN-101", "extension_text": "x" * 50000},
    })
    assert oversized.status_code == 422
    assert client.get("/api/v1/ehr/mappings", headers=one).json() == []


def test_portal_cannot_link_a_user_from_another_tenant():
    headers = register_and_token("portalowner@example.com")
    register_and_token("foreignuser@example.com")
    patient = client.post("/api/v1/patients", headers=headers, json={
        "external_id": "SYN-FOREIGN", "first_name": "Alex", "last_name": "Sample",
    }).json()
    response = client.post("/api/v1/portal/access", headers=headers, json={
        "patient_id": patient["id"], "user_email": "foreignuser@example.com",
    })
    assert response.status_code == 404


def test_care_plans_tasks_and_portal_data_are_patient_and_tenant_scoped():
    staff = register_and_token("care-staff@example.com")
    portal_user = register_and_token("care-portal@example.com")
    other_tenant = register_and_token("care-other@example.com")
    added = client.post("/api/v1/workspace/members", headers=staff, json={
        "email": "care-portal@example.com", "role": "viewer",
    })
    assert added.status_code == 201
    patient_one = client.post("/api/v1/patients", headers=staff, json={
        "external_id": "SYN-CARE-1", "first_name": "Ari", "last_name": "Sample",
    }).json()
    patient_two = client.post("/api/v1/patients", headers=staff, json={
        "external_id": "SYN-CARE-2", "first_name": "Blair", "last_name": "Sample",
    }).json()
    plan_one = client.post("/api/v1/care/plans", headers=staff, json={
        "patient_id": patient_one["id"], "title": "Synthetic follow-up plan", "summary": "Review sample workflow tasks.",
    })
    plan_two = client.post("/api/v1/care/plans", headers=staff, json={
        "patient_id": patient_two["id"], "title": "Private second-patient plan",
    })
    assert plan_one.status_code == 201
    assert plan_two.status_code == 201
    task_one = client.post("/api/v1/care/tasks", headers=staff, json={
        "patient_id": patient_one["id"], "care_plan_id": plan_one.json()["id"], "title": "Synthetic check-in",
        "details": "Confirm the sample follow-up schedule.",
    })
    task_two = client.post("/api/v1/care/tasks", headers=staff, json={
        "patient_id": patient_two["id"], "care_plan_id": plan_two.json()["id"], "title": "Other patient task",
    })
    assert task_one.status_code == 201
    assert task_two.status_code == 201
    assert client.post("/api/v1/care/tasks", headers=staff, json={
        "patient_id": patient_one["id"], "care_plan_id": plan_two.json()["id"], "title": "Mismatched plan",
    }).status_code == 404
    assert client.patch(f"/api/v1/care/tasks/{task_one.json()['id']}", headers=staff, json={"status": "completed"}).json()["status"] == "completed"
    assert client.get("/api/v1/care/tasks", headers=other_tenant).json() == []
    assert client.post("/api/v1/portal/access", headers=staff, json={
        "patient_id": patient_one["id"], "user_email": "care-portal@example.com",
    }).status_code == 201
    portal_care = client.get("/api/v1/portal/me/care", headers=portal_user)
    assert portal_care.status_code == 200
    assert [plan["id"] for plan in portal_care.json()["care_plans"]] == [plan_one.json()["id"]]
    assert [task["id"] for task in portal_care.json()["tasks"]] == [task_one.json()["id"]]
    assert portal_care.json()["patient_scope"] == "linked_patient_only"
    staff_workspace_id = client.get("/api/v1/workspaces", headers=staff).json()[0]["id"]
    portal_staff_headers = {**portal_user, "X-Organization-ID": staff_workspace_id}
    assert client.post("/api/v1/care/tasks", headers=portal_staff_headers, json={
        "patient_id": patient_one["id"], "title": "Viewer cannot create this",
    }).status_code == 403


def test_cross_tenant_isolation_matrix_for_patient_documents_care_billing_and_portal():
    owner = register_and_token("isolation-owner@example.com")
    other = register_and_token("isolation-other@example.com")
    portal = register_and_token("isolation-portal@example.com")
    other_workspace = client.get("/api/v1/workspaces", headers=other).json()[0]["id"]

    patient = client.post("/api/v1/patients", headers=owner, json={
        "external_id": "SYN-ISOLATION-1", "first_name": "Taylor", "last_name": "Sample",
    }).json()
    assert client.get(f"/api/v1/patients/{patient['id']}", headers=other).status_code == 404
    assert client.patch(f"/api/v1/patients/{patient['id']}", headers=other, json={"status": "archived"}).status_code == 404
    assert client.post("/api/v1/rpm/observations", headers=other, json={
        "patient_id": patient["id"], "kind": "heart_rate", "value": 72, "unit": "bpm",
    }).status_code == 404
    assert client.get("/api/v1/patients", headers=other).json() == []

    document = client.post("/api/v1/knowledge/documents", headers=owner, json={
        "title": "Synthetic isolation source", "source_label": "Synthetic source",
        "content": "Synthetic follow-up scheduling guidance for organization testing.",
    }).json()
    assert all(row["id"] != document["id"] for row in client.get("/api/v1/knowledge/documents", headers=other).json())
    assert client.patch(f"/api/v1/knowledge/documents/{document['id']}", headers=other, json={"title": "Changed"}).status_code == 404
    assert client.delete(f"/api/v1/knowledge/documents/{document['id']}", headers=other).status_code == 404
    retrieval = client.post("/api/v1/assistant/query", headers=other, json={"question": "Synthetic follow-up scheduling"}).json()
    assert retrieval["citations"] == []

    plan = client.post("/api/v1/care/plans", headers=owner, json={
        "patient_id": patient["id"], "title": "Synthetic isolation plan",
    }).json()
    task = client.post("/api/v1/care/tasks", headers=owner, json={
        "patient_id": patient["id"], "care_plan_id": plan["id"], "title": "Synthetic isolation task",
    }).json()
    assert client.get("/api/v1/care/plans", headers=other).json() == []
    assert client.get("/api/v1/care/tasks", headers=other).json() == []
    assert client.patch(f"/api/v1/care/plans/{plan['id']}", headers=other, json={"status": "completed"}).status_code == 404
    assert client.patch(f"/api/v1/care/tasks/{task['id']}", headers=other, json={"status": "completed"}).status_code == 404

    invoice = client.post("/api/v1/billing/entries", headers=owner, json={
        "description": "Synthetic isolation invoice", "amount_cents": 1000, "period": "2026-12",
    }).json()
    assert client.get("/api/v1/billing/summary", headers=other).json()["entries"] == []
    assert client.patch(f"/api/v1/billing/entries/{invoice['id']}", headers=other, json={
        "status": "simulated_issued",
    }).status_code == 404

    assert client.post("/api/v1/workspace/members", headers=owner, json={
        "email": "isolation-portal@example.com", "role": "viewer",
    }).status_code == 201
    sibling = client.post("/api/v1/patients", headers=owner, json={
        "external_id": "SYN-ISOLATION-2", "first_name": "Jordan", "last_name": "Sample",
    }).json()
    assert client.post("/api/v1/portal/access", headers=owner, json={
        "patient_id": patient["id"], "user_email": "isolation-portal@example.com",
    }).status_code == 201
    portal_result = client.get("/api/v1/portal/me", headers=portal).json()
    portal_care = client.get("/api/v1/portal/me/care", headers=portal).json()
    assert portal_result["patient"]["id"] == patient["id"]
    assert portal_care["patient_scope"] == "linked_patient_only"
    assert [row["id"] for row in portal_care["care_plans"]] == [plan["id"]]
    assert [row["id"] for row in portal_care["tasks"]] == [task["id"]]
    assert client.get("/api/v1/portal/me", headers={**portal, "X-Organization-ID": other_workspace}).json()["patient"]["id"] == patient["id"]
    assert client.post("/api/v1/portal/access", headers=other, json={
        "patient_id": sibling["id"], "user_email": "isolation-portal@example.com",
    }).status_code == 404


def test_appointment_staff_and_portal_lifecycle_is_patient_and_tenant_scoped():
    staff = register_and_token("appointment-staff@example.com")
    other = register_and_token("appointment-other@example.com")
    portal = register_and_token("appointment-portal@example.com")
    patient = client.post("/api/v1/patients", headers=staff, json={
        "external_id": "SYN-APPT-1", "first_name": "Quinn", "last_name": "Sample",
    }).json()
    other_patient = client.post("/api/v1/patients", headers=other, json={
        "external_id": "SYN-APPT-2", "first_name": "Reese", "last_name": "Sample",
    }).json()
    assert client.post("/api/v1/workspace/members", headers=staff, json={
        "email": "appointment-portal@example.com", "role": "viewer",
    }).status_code == 201

    scheduled_at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    staff_workspace_id = client.get("/api/v1/workspaces", headers=staff).json()[0]["id"]
    portal_staff_headers = {**portal, "X-Organization-ID": staff_workspace_id}
    assert client.post("/api/v1/appointments", headers=portal_staff_headers, json={
        "patient_id": patient["id"], "scheduled_at": scheduled_at,
    }).status_code == 403
    direct = client.post("/api/v1/appointments", headers=staff, json={
        "patient_id": patient["id"], "scheduled_at": scheduled_at, "duration_minutes": 45,
        "reason": "Synthetic follow-up",
    })
    assert direct.status_code == 201
    direct_id = direct.json()["id"]
    assert direct.json()["status"] == "scheduled"
    assert direct.json()["synthetic"] is True
    assert client.get("/api/v1/appointments", headers=other).json() == []
    assert client.patch(f"/api/v1/appointments/{direct_id}", headers=other, json={"status": "completed"}).status_code == 404
    assert client.post("/api/v1/appointments", headers=other, json={
        "patient_id": patient["id"], "scheduled_at": scheduled_at,
    }).status_code == 404

    assert client.post("/api/v1/portal/access", headers=staff, json={
        "patient_id": patient["id"], "user_email": "appointment-portal@example.com",
    }).status_code == 201
    requested = client.post("/api/v1/portal/me/appointments", headers=portal, json={
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
        "duration_minutes": 30, "reason": "Synthetic portal request",
    })
    assert requested.status_code == 201
    request_id = requested.json()["id"]
    portal_list = client.get("/api/v1/portal/me/appointments", headers=portal).json()
    assert {item["id"] for item in portal_list["appointments"]} == {direct_id, request_id}
    assert client.post(f"/api/v1/portal/me/appointments/{request_id}/cancel", headers=other).status_code == 403
    assert client.post(f"/api/v1/appointments", headers=other, json={
        "patient_id": other_patient["id"], "scheduled_at": scheduled_at,
    }).status_code == 201
    other_appointment_id = client.get("/api/v1/appointments", headers=other).json()[0]["id"]
    assert client.post(f"/api/v1/portal/me/appointments/{other_appointment_id}/cancel", headers=portal).status_code == 404

    accepted = client.patch(f"/api/v1/appointments/{request_id}", headers=staff, json={"status": "scheduled"})
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "scheduled"
    assert client.post(f"/api/v1/portal/me/appointments/{request_id}/cancel", headers=portal).json()["status"] == "cancelled"
    assert client.post(f"/api/v1/portal/me/appointments/{request_id}/cancel", headers=portal).status_code == 409
    assert client.patch(f"/api/v1/appointments/{direct_id}", headers=staff, json={"status": "completed"}).json()["status"] == "completed"
    assert client.patch(f"/api/v1/appointments/{direct_id}", headers=staff, json={"status": "scheduled"}).status_code == 409

    assert client.post("/api/v1/appointments", headers=staff, json={
        "patient_id": patient["id"], "scheduled_at": "2026-12-31T10:00:00", "duration_minutes": 60,
    }).status_code == 422
    assert client.post("/api/v1/appointments", headers=staff, json={
        "patient_id": patient["id"], "scheduled_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
    }).status_code == 422
    assert client.post("/api/v1/appointments", headers=staff, json={
        "patient_id": patient["id"], "scheduled_at": scheduled_at, "duration_minutes": 4,
    }).status_code == 422


def test_portal_access_revocation_is_tenant_scoped_and_regrantable():
    owner = register_and_token("portal-revoke-owner@example.com")
    other = register_and_token("portal-revoke-other@example.com")
    portal = register_and_token("portal-revoke-user@example.com")
    patient = client.post("/api/v1/patients", headers=owner, json={
        "external_id": "SYN-PORTAL-REVOKE", "first_name": "Avery", "last_name": "Sample",
    }).json()
    assert client.post("/api/v1/workspace/members", headers=owner, json={
        "email": "portal-revoke-user@example.com", "role": "viewer",
    }).status_code == 201
    assert client.post("/api/v1/portal/access", headers=owner, json={
        "patient_id": patient["id"], "user_email": "portal-revoke-user@example.com",
    }).status_code == 201
    assert client.get("/api/v1/portal/me", headers=portal).status_code == 200
    assert client.delete(f"/api/v1/portal/access/{patient['id']}", headers=other).status_code == 404
    assert client.get("/api/v1/portal/me", headers=portal).status_code == 200
    assert client.delete(f"/api/v1/portal/access/{patient['id']}", headers=owner).status_code == 204
    assert client.get("/api/v1/portal/me", headers=portal).status_code == 403
    assert client.get("/api/v1/portal/me/care", headers=portal).status_code == 403
    assert client.get("/api/v1/portal/me/appointments", headers=portal).status_code == 403
    reactivated = client.post("/api/v1/portal/access", headers=owner, json={
        "patient_id": patient["id"], "user_email": "portal-revoke-user@example.com",
    })
    assert reactivated.status_code == 201
    assert reactivated.json()["reactivated"] is True
    assert client.get("/api/v1/portal/me", headers=portal).status_code == 200


def test_workspace_selection_and_member_role_management():
    owner = register_and_token("orgowner@example.com")
    teammate = register_and_token("orgteammate@example.com")
    owner_space = client.get("/api/v1/workspaces", headers=owner).json()[0]
    added = client.post("/api/v1/workspace/members", headers=owner, json={
        "email": "orgteammate@example.com", "role": "viewer",
    })
    assert added.status_code == 201
    workspaces = client.get("/api/v1/workspaces", headers=teammate).json()
    assert len(workspaces) == 2
    selected = client.get("/api/v1/workspace", headers={
        **teammate, "X-Organization-ID": owner_space["id"],
    })
    assert selected.json()["role"] == "viewer"
    denied = client.post("/api/v1/patients", headers={
        **teammate, "X-Organization-ID": owner_space["id"],
    }, json={"external_id": "SYN-ROLE", "first_name": "Riley", "last_name": "Sample"})
    assert denied.status_code == 403
    updated = client.patch(f"/api/v1/workspace/members/{added.json()['user_id']}", headers=owner, json={"role": "clinician"})
    assert updated.status_code == 200
    removed = client.delete(f"/api/v1/workspace/members/{added.json()['user_id']}", headers=owner)
    assert removed.status_code == 204
    owner_member = client.get("/api/v1/workspace/members", headers=owner).json()[0]
    last_admin = client.delete(f"/api/v1/workspace/members/{owner_member['user_id']}", headers=owner)
    assert last_admin.status_code == 409
