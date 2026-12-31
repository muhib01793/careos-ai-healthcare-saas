from uuid import UUID
from datetime import datetime, timedelta, timezone
import math
import re
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_membership, require_roles
from app.db.session import get_db
from app.models import Appointment, AuditEvent, BillingEntry, CarePlan, CareTask, Device, EHRMapping, IntegrationConnection, KnowledgeDocument, Membership, Observation, Organization, Patient, PortalAccess, RPMAlert, RPMThreshold, User, VoiceEvent, VoiceSession
from app.services.workload_model import model_report, predict_workload
from app.services.voice_provider import voice_provider
from app.services.ehr_adapter import ehr_adapter
from app.services.clinical_assistant import AssistantProviderError, assistant_provider
from app.services.synthetic_review_model import FEATURE_NAMES as REVIEW_FEATURES, MODEL as synthetic_review_model

router = APIRouter(tags=["platform"])


class PatientCreate(BaseModel):
    external_id: str = Field(min_length=1, max_length=80)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    birth_year: int | None = Field(default=None, ge=1900, le=2100)


class PatientUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    status: str | None = Field(default=None, pattern="^(active|inactive|archived)$")


class MemberCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(pattern="^(admin|clinician|viewer)$")


class MemberUpdate(BaseModel):
    role: str = Field(pattern="^(admin|clinician|viewer)$")


class ObservationCreate(BaseModel):
    patient_id: UUID
    kind: str = Field(min_length=1, max_length=40)
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=20)


class IntegrationCreate(BaseModel):
    category: str = Field(pattern="^(ehr|device|voice|billing|knowledge)$")
    provider: str = Field(min_length=1, max_length=80)


class ThresholdCreate(BaseModel):
    kind: str = Field(min_length=1, max_length=40)
    operator: str = Field(pattern="^(gt|lt|ge|le)$")
    threshold: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=20)


class WorkloadForecastRequest(BaseModel):
    staff_available: bool


class SyntheticReviewFeatures(BaseModel):
    age_years: float = Field(ge=18, le=110, allow_inf_nan=False)
    heart_rate_bpm: float = Field(ge=30, le=250, allow_inf_nan=False)
    spo2_percent: float = Field(ge=50, le=100, allow_inf_nan=False)
    systolic_bp_mmhg: float = Field(ge=50, le=250, allow_inf_nan=False)
    heart_rate_delta_bpm: float = Field(ge=-100, le=100, allow_inf_nan=False)


class DeviceCreate(BaseModel):
    patient_id: UUID
    device_key: str = Field(min_length=1, max_length=100)
    device_type: str = Field(min_length=1, max_length=40)


class VoiceSessionCreate(BaseModel):
    patient_id: UUID | None = None
    purpose: str = Field(pattern="^(check_in|medication_reminder|appointment_reminder|follow_up)$")


class VoiceTransitionRequest(BaseModel):
    status: str = Field(pattern="^(simulated_in_progress|simulated_completed|simulated_cancelled)$")


class VoiceEventCreate(BaseModel):
    speaker: str = Field(pattern="^(agent|patient|clinician|system)$")
    content: str = Field(min_length=1, max_length=2000)


class KnowledgeDocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source_label: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=30, max_length=50000)


class KnowledgeDocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    source_label: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=30, max_length=50000)


class AssistantQuery(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class PortalLinkCreate(BaseModel):
    patient_id: UUID
    user_email: str = Field(min_length=3, max_length=320)


class AppointmentDetails(BaseModel):
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, ge=5, le=240)
    reason: str = Field(default="", max_length=200)

    @field_validator("scheduled_at")
    @classmethod
    def require_future_timezone_aware_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Appointment time must include a timezone")
        normalized = value.astimezone(timezone.utc)
        if normalized <= datetime.now(timezone.utc):
            raise ValueError("Appointment time must be in the future")
        return normalized


class AppointmentSchedule(AppointmentDetails):
    patient_id: UUID


class AppointmentStatusUpdate(BaseModel):
    status: str = Field(pattern="^(scheduled|cancelled|completed|no_show)$")


class CarePlanCreate(BaseModel):
    patient_id: UUID
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=5000)


class CarePlanUpdate(BaseModel):
    status: str = Field(pattern="^(active|completed|archived)$")


class CareTaskCreate(BaseModel):
    patient_id: UUID
    care_plan_id: UUID | None = None
    assigned_to_user_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    details: str = Field(default="", max_length=5000)
    due_at: datetime | None = None


class CareTaskUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(open|in_progress|completed|cancelled)$")
    assigned_to_user_id: UUID | None = None
    due_at: datetime | None = None


class BillingEntryCreate(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    amount_cents: int = Field(ge=0, le=100000000)
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class BillingEntryUpdate(BaseModel):
    status: str = Field(pattern="^(simulated_issued|simulated_void)$")


class EHRMappingCreate(BaseModel):
    resource_type: str = Field(pattern="^(Patient|Observation)$")
    local_id: str = Field(min_length=1, max_length=100)
    external_id: str | None = Field(default=None, max_length=120)


class EHRImportPreview(BaseModel):
    resource: dict[str, object]

    @field_validator("resource")
    @classmethod
    def enforce_resource_size(cls, value: dict[str, object]) -> dict[str, object]:
        if len(json.dumps(value, separators=(",", ":"))) > 50000:
            raise ValueError("FHIR import preview exceeds 50,000 characters")
        return value


def patient_json(row: Patient) -> dict:
    return {"id": str(row.id), "external_id": row.external_id, "first_name": row.first_name,
            "last_name": row.last_name, "birth_year": row.birth_year, "status": row.status,
            "is_synthetic": row.is_synthetic, "created_at": row.created_at}


def record_audit(db: Session, membership: Membership, action: str, resource_type: str, resource_id: UUID | str, details: str = "") -> None:
    db.add(AuditEvent(organization_id=membership.organization_id, actor_user_id=membership.user_id,
                      action=action, resource_type=resource_type, resource_id=str(resource_id), details=details[:300]))


@router.get("/workspaces")
def list_workspaces(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Organization, Membership.role).join(Membership, Membership.organization_id == Organization.id)
                      .where(Membership.user_id == user.id).order_by(Organization.name)).all()
    return [{"id": str(organization.id), "name": organization.name, "slug": organization.slug, "role": role}
            for organization, role in rows]


@router.get("/workspace")
def workspace(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    patients = db.scalar(select(func.count(Patient.id)).where(Patient.organization_id == membership.organization_id)) or 0
    return {"organization_id": str(membership.organization_id), "role": membership.role,
            "patient_count": patients, "data_notice": "Use synthetic data only. No clinical service is connected."}


@router.get("/workspace/members")
def list_members(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.execute(select(User.id, User.email, Membership.role, Membership.created_at)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.organization_id == membership.organization_id).order_by(User.email)).all()
    return [{"user_id": str(user_id), "email": email, "role": role, "joined_at": created_at}
            for user_id, email, role, created_at in rows]


@router.post("/workspace/members", status_code=status.HTTP_201_CREATED)
def add_member(payload: MemberCreate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower(), User.is_active.is_(True)))
    if user is None:
        raise HTTPException(status_code=404, detail="Active account not found; invitations are not configured")
    if db.scalar(select(Membership.id).where(Membership.organization_id == membership.organization_id, Membership.user_id == user.id)):
        raise HTTPException(status_code=409, detail="Account is already a member of this organization")
    row = Membership(organization_id=membership.organization_id, user_id=user.id, role=payload.role)
    db.add(row)
    db.flush()
    record_audit(db, membership, "membership.added", "membership", row.id, f"Added member with {payload.role} role")
    db.commit()
    return {"user_id": str(user.id), "email": user.email, "role": row.role}


@router.patch("/workspace/members/{user_id}")
def update_member_role(user_id: UUID, payload: MemberUpdate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    row = db.scalar(select(Membership).where(Membership.organization_id == membership.organization_id, Membership.user_id == user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Organization member not found")
    if row.role == "admin" and payload.role != "admin":
        admins = db.scalar(select(func.count(Membership.id)).where(Membership.organization_id == membership.organization_id, Membership.role == "admin")) or 0
        if admins <= 1:
            raise HTTPException(status_code=409, detail="The organization must retain at least one admin")
    row.role = payload.role
    record_audit(db, membership, "membership.role_changed", "membership", row.id, f"Member role changed to {payload.role}")
    db.commit()
    return {"user_id": str(row.user_id), "role": row.role}


@router.delete("/workspace/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: UUID, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    row = db.scalar(select(Membership).where(Membership.organization_id == membership.organization_id, Membership.user_id == user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Organization member not found")
    if row.role == "admin":
        admins = db.scalar(select(func.count(Membership.id)).where(Membership.organization_id == membership.organization_id, Membership.role == "admin")) or 0
        if admins <= 1:
            raise HTTPException(status_code=409, detail="The organization must retain at least one admin")
    record_audit(db, membership, "membership.removed", "membership", row.id, "Organization member removed")
    db.delete(row)
    db.commit()


@router.get("/patients")
def list_patients(q: str | None = Query(default=None, max_length=100), membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    query = select(Patient).where(Patient.organization_id == membership.organization_id)
    if q:
        needle = f"%{q.strip()}%"
        query = query.where((Patient.first_name.ilike(needle)) | (Patient.last_name.ilike(needle)) | (Patient.external_id.ilike(needle)))
    return [patient_json(row) for row in db.scalars(query.order_by(Patient.last_name, Patient.first_name).limit(200)).all()]


@router.post("/patients", status_code=status.HTTP_201_CREATED)
def create_patient(payload: PatientCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    existing = db.scalar(select(Patient).where(Patient.organization_id == membership.organization_id, Patient.external_id == payload.external_id))
    if existing:
        raise HTTPException(status_code=409, detail="Patient external ID already exists in this organization")
    row = Patient(organization_id=membership.organization_id, **payload.model_dump(), is_synthetic=True)
    db.add(row)
    db.flush()
    record_audit(db, membership, "patient.created", "patient", row.id, "Synthetic patient record created")
    db.commit()
    db.refresh(row)
    return patient_json(row)


@router.get("/patients/{patient_id}")
def get_patient(patient_id: UUID, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(Patient.id == patient_id, Patient.organization_id == membership.organization_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient_json(patient)


@router.patch("/patients/{patient_id}")
def update_patient(patient_id: UUID, payload: PatientUpdate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(Patient.id == patient_id, Patient.organization_id == membership.organization_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="Provide at least one patient field to update")
    for field, value in values.items():
        setattr(patient, field, value)
    record_audit(db, membership, "patient.updated", "patient", patient.id, "Synthetic patient record updated")
    db.commit()
    db.refresh(patient)
    return patient_json(patient)


@router.get("/rpm/observations")
def list_observations(patient_id: UUID | None = None, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    query = select(Observation).where(Observation.organization_id == membership.organization_id)
    if patient_id:
        query = query.where(Observation.patient_id == patient_id)
    rows = db.scalars(query.order_by(Observation.recorded_at.desc()).limit(200)).all()
    return [{"id": str(row.id), "patient_id": str(row.patient_id), "kind": row.kind, "value": row.value,
             "unit": row.unit, "source": row.source, "recorded_at": row.recorded_at} for row in rows]


@router.post("/rpm/observations", status_code=status.HTTP_201_CREATED)
def add_observation(payload: ObservationCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    row = Observation(organization_id=membership.organization_id, source="simulated", **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    thresholds = db.scalars(select(RPMThreshold).where(RPMThreshold.organization_id == membership.organization_id, RPMThreshold.kind == row.kind, RPMThreshold.unit == row.unit, RPMThreshold.is_active.is_(True))).all()
    for rule in thresholds:
        matched = {"gt": row.value > rule.threshold, "lt": row.value < rule.threshold, "ge": row.value >= rule.threshold, "le": row.value <= rule.threshold}[rule.operator]
        if matched:
            db.add(RPMAlert(organization_id=membership.organization_id, patient_id=row.patient_id, observation_id=row.id,
                            title=f"{row.kind} {rule.operator} {rule.threshold:g} {row.unit}"))
    record_audit(db, membership, "rpm.observation.created", "observation", row.id, "Synthetic observation recorded")
    db.commit()
    return {"id": str(row.id), "patient_id": str(row.patient_id), "kind": row.kind, "value": row.value, "unit": row.unit, "source": row.source, "recorded_at": row.recorded_at}


@router.get("/analytics/summary")
def analytics_summary(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Patient.id)).where(Patient.organization_id == membership.organization_id)) or 0
    obs = db.scalar(select(func.count(Observation.id)).where(Observation.organization_id == membership.organization_id)) or 0
    alerts = db.scalar(select(func.count(RPMAlert.id)).where(RPMAlert.organization_id == membership.organization_id, RPMAlert.status == "open")) or 0
    return {"simulated": True, "clinical_decision_support": False, "patients": total, "observations": obs,
            "alerts": alerts, "message": "Operational counts only; the separate demo workload forecast is non-clinical."}


@router.get("/analytics/workload-model")
def workload_model_status(membership: Membership = Depends(get_membership)):
    return model_report()


@router.post("/analytics/workload-forecast")
def workload_forecast(payload: WorkloadForecastRequest, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    open_alerts = db.scalar(select(func.count(RPMAlert.id)).where(
        RPMAlert.organization_id == membership.organization_id, RPMAlert.status == "open"
    )) or 0
    observations_24h = db.scalar(select(func.count(Observation.id)).where(
        Observation.organization_id == membership.organization_id, Observation.recorded_at >= cutoff
    )) or 0
    result = predict_workload(open_alerts, observations_24h, datetime.now(timezone.utc).hour, payload.staff_available)
    result["tenant_scope"] = "current organization aggregates"
    return result


@router.get("/analytics/synthetic-review-model")
def synthetic_review_model_status(membership: Membership = Depends(get_membership)):
    return synthetic_review_model.report()


@router.post("/analytics/synthetic-review-priority/{patient_id}")
def predict_synthetic_review_priority(patient_id: UUID,
                                      membership: Membership = Depends(require_roles("admin", "clinician")),
                                      db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(
        Patient.id == patient_id, Patient.organization_id == membership.organization_id
    ))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not patient.is_synthetic:
        raise HTTPException(status_code=422, detail="Synthetic review model accepts synthetic patient records only")
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    rows = db.scalars(select(Observation).where(
        Observation.organization_id == membership.organization_id,
        Observation.patient_id == patient.id,
        Observation.kind.in_(("heart_rate", "spo2", "systolic_bp")),
        Observation.source == "simulated",
    ).order_by(Observation.recorded_at.desc()).limit(300)).all()
    histories: dict[str, list[Observation]] = {kind: [] for kind in ("heart_rate", "spo2", "systolic_bp")}
    for row in rows:
        recorded_at = row.recorded_at
        if recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=timezone.utc)
        if recorded_at >= cutoff:
            histories[row.kind].append(row)
    if any(not histories[kind] for kind in histories):
        raise HTTPException(status_code=422, detail="Synthetic review proxy requires recent simulated heart_rate, spo2, and systolic_bp observations")
    expected_units = {"heart_rate": {"bpm"}, "spo2": {"%", "percent"}, "systolic_bp": {"mmhg"}}
    for kind, history in histories.items():
        if history[0].unit.strip().lower() not in expected_units[kind]:
            raise HTTPException(status_code=422, detail=f"Synthetic review proxy received an unsupported {kind} unit")
    age_years = datetime.now(timezone.utc).year - patient.birth_year if patient.birth_year else 60
    heart_rate_history = histories["heart_rate"]
    features = {
        "age_years": float(age_years),
        "heart_rate_bpm": float(heart_rate_history[0].value),
        "spo2_percent": float(histories["spo2"][0].value),
        "systolic_bp_mmhg": float(histories["systolic_bp"][0].value),
        "heart_rate_delta_bpm": float(heart_rate_history[0].value - heart_rate_history[1].value) if len(heart_rate_history) > 1 else 0.0,
    }
    try:
        validated_features = SyntheticReviewFeatures(**features)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Synthetic observations are outside the model input bounds") from None
    values = [getattr(validated_features, feature) for feature in REVIEW_FEATURES]
    probability = synthetic_review_model.predict_probability(values)
    priority = "elevated_review_prompt" if probability >= synthetic_review_model.threshold else "baseline_review_prompt"
    record_audit(db, membership, "analytics.synthetic_review_prediction", "patient", patient.id,
                 f"{synthetic_review_model.report()['model_version']}; {priority}; synthetic only")
    db.commit()
    return {
        "patient_id": str(patient.id),
        "model_version": synthetic_review_model.report()["model_version"],
        "synthetic_label_probability": round(probability, 4),
        "simulated_review_priority": priority,
        "decision_threshold": synthetic_review_model.threshold,
        "features_used": features,
        "source_window": "seven_days_of_simulated_observations",
        "synthetic_model": True,
        "clinical_decision_support": False,
        "clinician_review_required": True,
        "message": "This score estimates only an invented synthetic label. It is not a clinical risk estimate, diagnosis, triage result, or treatment recommendation.",
    }


@router.get("/analytics/monitoring-priorities")
def monitoring_priorities(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.execute(select(Patient.id, Patient.external_id, Patient.first_name, Patient.last_name, func.count(RPMAlert.id))
        .join(RPMAlert, RPMAlert.patient_id == Patient.id)
        .where(Patient.organization_id == membership.organization_id, RPMAlert.organization_id == membership.organization_id, RPMAlert.status == "open")
        .group_by(Patient.id, Patient.external_id, Patient.first_name, Patient.last_name)
        .order_by(func.count(RPMAlert.id).desc())).all()
    return {"simulated": True, "clinical_decision_support": False, "method": "open_threshold_alert_count",
            "review_items": [{"patient_id": str(patient_id), "external_id": external_id, "patient_name": f"{first_name} {last_name}",
                              "open_alerts": int(alert_count), "label": "review_open_alerts"}
                             for patient_id, external_id, first_name, last_name, alert_count in rows],
            "message": "This is a rule-based work queue, not an AI/ML risk prediction or diagnosis. Clinician review is required."}


@router.get("/rpm/devices")
def list_devices(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(Device).where(Device.organization_id == membership.organization_id).order_by(Device.created_at.desc())).all()
    return [{"id": str(r.id), "patient_id": str(r.patient_id), "device_key": r.device_key, "device_type": r.device_type, "status": r.status, "simulated": r.is_simulated} for r in rows]


@router.post("/rpm/devices", status_code=status.HTTP_201_CREATED)
def enroll_device(payload: DeviceCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    device = Device(organization_id=membership.organization_id, **payload.model_dump(), is_simulated=True)
    db.add(device)
    db.flush()
    record_audit(db, membership, "rpm.device.enrolled", "device", device.id, "Simulated device enrolled")
    try:
        db.commit()
    except Exception as error:
        db.rollback()
        if db.scalar(select(Device).where(Device.organization_id == membership.organization_id, Device.device_key == payload.device_key)):
            raise HTTPException(status_code=409, detail="Device key already exists in this organization") from error
        raise
    db.refresh(device)
    return {"id": str(device.id), "patient_id": str(device.patient_id), "device_key": device.device_key, "device_type": device.device_type, "status": device.status, "simulated": True}


@router.get("/rpm/thresholds")
def list_thresholds(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(RPMThreshold).where(RPMThreshold.organization_id == membership.organization_id)).all()
    return [{"id": str(r.id), "kind": r.kind, "operator": r.operator, "threshold": r.threshold, "unit": r.unit, "is_active": r.is_active} for r in rows]


@router.post("/rpm/thresholds", status_code=status.HTTP_201_CREATED)
def create_threshold(payload: ThresholdCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    if db.scalar(select(RPMThreshold).where(RPMThreshold.organization_id == membership.organization_id, RPMThreshold.kind == payload.kind)):
        raise HTTPException(status_code=409, detail="A threshold for this observation kind already exists")
    rule = RPMThreshold(organization_id=membership.organization_id, **payload.model_dump())
    db.add(rule)
    db.flush()
    record_audit(db, membership, "rpm.threshold.created", "rpm_threshold", rule.id, "Monitoring threshold configured")
    db.commit()
    db.refresh(rule)
    return {"id": str(rule.id), "kind": rule.kind, "operator": rule.operator, "threshold": rule.threshold, "unit": rule.unit, "is_active": rule.is_active}


@router.get("/rpm/alerts")
def list_alerts(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(RPMAlert).where(RPMAlert.organization_id == membership.organization_id).order_by(RPMAlert.triggered_at.desc()).limit(200)).all()
    return [{"id": str(r.id), "patient_id": str(r.patient_id), "observation_id": str(r.observation_id), "title": r.title, "status": r.status, "triggered_at": r.triggered_at} for r in rows]


@router.post("/rpm/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: UUID, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    alert = db.scalar(select(RPMAlert).where(RPMAlert.id == alert_id, RPMAlert.organization_id == membership.organization_id))
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.status = "acknowledged"
    record_audit(db, membership, "rpm.alert.acknowledged", "rpm_alert", alert.id, "Alert acknowledged")
    db.commit()
    return {"id": str(alert.id), "status": alert.status}


@router.get("/integrations")
def list_integrations(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(IntegrationConnection).where(IntegrationConnection.organization_id == membership.organization_id)).all()
    return [{"id": str(r.id), "category": r.category, "provider": r.provider, "status": r.status, "simulated": True, "details": r.details} for r in rows]


@router.post("/integrations", status_code=status.HTTP_201_CREATED)
def configure_integration(payload: IntegrationCreate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    row = IntegrationConnection(organization_id=membership.organization_id, category=payload.category, provider=payload.provider,
                                status="simulated", details="Configuration record only; no external provider is connected.")
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": str(row.id), "category": row.category, "provider": row.provider, "status": row.status,
            "simulated": True, "details": row.details}


@router.get("/voice/status")
def voice_status(membership: Membership = Depends(get_membership)):
    return {"available": False, "workflow_requests_enabled": True, "simulated": True,
            "message": "Workflow sessions can be queued locally; no call or speech provider is connected."}


@router.get("/voice/sessions")
def list_voice_sessions(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(VoiceSession).where(VoiceSession.organization_id == membership.organization_id).order_by(VoiceSession.created_at.desc()).limit(100)).all()
    return [{"id": str(r.id), "patient_id": str(r.patient_id) if r.patient_id else None, "purpose": r.purpose, "status": r.status, "simulated": r.is_simulated, "external_call_placed": False, "created_at": r.created_at} for r in rows]


@router.post("/voice/sessions", status_code=status.HTTP_201_CREATED)
def queue_voice_session(payload: VoiceSessionCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    if payload.patient_id and db.scalar(select(Patient.id).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id)) is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    dispatch = voice_provider.dispatch(payload.purpose)
    session = VoiceSession(organization_id=membership.organization_id, **payload.model_dump(), is_simulated=dispatch.simulated, status=dispatch.status)
    db.add(session)
    db.flush()
    db.add(VoiceEvent(organization_id=membership.organization_id, voice_session_id=session.id, event_type="status", speaker="system",
                      content="Workflow request entered simulated mode; no external call was placed.", is_simulated=True))
    record_audit(db, membership, "voice.workflow.queued", "voice_session", session.id, "Simulated workflow request saved; no call placed")
    db.commit()
    db.refresh(session)
    return {"id": str(session.id), "patient_id": str(session.patient_id) if session.patient_id else None, "purpose": session.purpose,
            "status": session.status, "provider": dispatch.provider, "simulated": True, "external_call_placed": dispatch.external_call_placed,
            "message": "Saved as a simulated workflow request. No phone call was placed."}


@router.post("/voice/sessions/{session_id}/transition")
def transition_voice_session(session_id: UUID, payload: VoiceTransitionRequest, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    session = db.scalar(select(VoiceSession).where(
        VoiceSession.id == session_id, VoiceSession.organization_id == membership.organization_id
    ))
    if session is None:
        raise HTTPException(status_code=404, detail="Voice workflow request not found")
    if not session.is_simulated:
        raise HTTPException(status_code=409, detail="Only simulated voice requests can be changed in this environment")
    transitions = {
        "simulated_queued": {"simulated_in_progress", "simulated_cancelled"},
        "simulated_in_progress": {"simulated_completed", "simulated_cancelled"},
    }
    if payload.status not in transitions.get(session.status, set()):
        raise HTTPException(status_code=409, detail="Invalid simulated voice workflow status transition")
    session.status = payload.status
    db.add(VoiceEvent(organization_id=membership.organization_id, voice_session_id=session.id, event_type="status", speaker="system",
                      content=f"Simulated workflow status changed to {payload.status}.", is_simulated=True))
    record_audit(db, membership, "voice.workflow.status_changed", "voice_session", session.id, f"Simulated status changed to {payload.status}")
    db.commit()
    return {"id": str(session.id), "status": session.status, "simulated": True, "external_call_placed": False}


@router.get("/voice/sessions/{session_id}/events")
def list_voice_events(session_id: UUID, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    session = db.scalar(select(VoiceSession).where(
        VoiceSession.id == session_id, VoiceSession.organization_id == membership.organization_id
    ))
    if session is None:
        raise HTTPException(status_code=404, detail="Voice workflow request not found")
    events = db.scalars(select(VoiceEvent).where(
        VoiceEvent.voice_session_id == session.id, VoiceEvent.organization_id == membership.organization_id
    ).order_by(VoiceEvent.created_at, VoiceEvent.id)).all()
    return [{"id": str(event.id), "event_type": event.event_type, "speaker": event.speaker, "content": event.content,
             "created_at": event.created_at, "simulated": event.is_simulated} for event in events]


@router.post("/voice/sessions/{session_id}/events", status_code=status.HTTP_201_CREATED)
def add_voice_event(session_id: UUID, payload: VoiceEventCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    session = db.scalar(select(VoiceSession).where(
        VoiceSession.id == session_id, VoiceSession.organization_id == membership.organization_id
    ))
    if session is None:
        raise HTTPException(status_code=404, detail="Voice workflow request not found")
    if not session.is_simulated or session.status not in {"simulated_queued", "simulated_in_progress"}:
        raise HTTPException(status_code=409, detail="Conversation history is writable only for an active simulated request")
    event = VoiceEvent(organization_id=membership.organization_id, voice_session_id=session.id, event_type="message",
                       speaker=payload.speaker, content=payload.content, is_simulated=True)
    db.add(event)
    record_audit(db, membership, "voice.workflow.event_added", "voice_session", session.id, "Synthetic conversation event added")
    db.commit()
    db.refresh(event)
    return {"id": str(event.id), "speaker": event.speaker, "simulated": True, "external_call_placed": False}


def _care_plan_json(plan: CarePlan) -> dict[str, object]:
    return {"id": str(plan.id), "patient_id": str(plan.patient_id), "title": plan.title, "summary": plan.summary,
            "status": plan.status, "created_at": plan.created_at, "updated_at": plan.updated_at}


def _care_task_json(task: CareTask) -> dict[str, object]:
    return {"id": str(task.id), "patient_id": str(task.patient_id), "care_plan_id": str(task.care_plan_id) if task.care_plan_id else None,
            "assigned_to_user_id": str(task.assigned_to_user_id) if task.assigned_to_user_id else None, "title": task.title,
            "details": task.details, "status": task.status, "due_at": task.due_at, "created_at": task.created_at}


def _appointment_json(appointment: Appointment) -> dict[str, object]:
    scheduled_at = appointment.scheduled_at
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    return {"id": str(appointment.id), "patient_id": str(appointment.patient_id),
            "scheduled_at": scheduled_at.isoformat(), "duration_minutes": appointment.duration_minutes,
            "reason": appointment.reason, "status": appointment.status, "synthetic": True,
            "created_at": appointment.created_at}


@router.get("/care/plans")
def list_care_plans(patient_id: UUID | None = None, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    query = select(CarePlan).where(CarePlan.organization_id == membership.organization_id)
    if patient_id:
        query = query.where(CarePlan.patient_id == patient_id)
    rows = db.scalars(query.order_by(CarePlan.created_at.desc()).limit(200)).all()
    return [_care_plan_json(row) for row in rows]


@router.post("/care/plans", status_code=status.HTTP_201_CREATED)
def create_care_plan(payload: CarePlanCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient.id).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    plan = CarePlan(organization_id=membership.organization_id, created_by_user_id=membership.user_id, **payload.model_dump())
    db.add(plan)
    db.flush()
    record_audit(db, membership, "care.plan.created", "care_plan", plan.id, "Synthetic care plan created")
    db.commit()
    db.refresh(plan)
    return _care_plan_json(plan)


@router.patch("/care/plans/{plan_id}")
def update_care_plan(plan_id: UUID, payload: CarePlanUpdate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    plan = db.scalar(select(CarePlan).where(CarePlan.id == plan_id, CarePlan.organization_id == membership.organization_id))
    if plan is None:
        raise HTTPException(status_code=404, detail="Care plan not found")
    plan.status = payload.status
    record_audit(db, membership, "care.plan.status_changed", "care_plan", plan.id, f"Synthetic plan status changed to {payload.status}")
    db.commit()
    db.refresh(plan)
    return _care_plan_json(plan)


@router.get("/care/tasks")
def list_care_tasks(patient_id: UUID | None = None, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    query = select(CareTask).where(CareTask.organization_id == membership.organization_id)
    if patient_id:
        query = query.where(CareTask.patient_id == patient_id)
    rows = db.scalars(query.order_by(CareTask.due_at, CareTask.created_at.desc()).limit(300)).all()
    return [_care_task_json(row) for row in rows]


@router.post("/care/tasks", status_code=status.HTTP_201_CREATED)
def create_care_task(payload: CareTaskCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient_exists = db.scalar(select(Patient.id).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id))
    if patient_exists is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if payload.care_plan_id and db.scalar(select(CarePlan.id).where(
        CarePlan.id == payload.care_plan_id, CarePlan.patient_id == payload.patient_id, CarePlan.organization_id == membership.organization_id
    )) is None:
        raise HTTPException(status_code=404, detail="Care plan not found for this patient")
    if payload.assigned_to_user_id and db.scalar(select(Membership.id).where(
        Membership.user_id == payload.assigned_to_user_id, Membership.organization_id == membership.organization_id
    )) is None:
        raise HTTPException(status_code=404, detail="Assignee is not a member of this organization")
    task = CareTask(organization_id=membership.organization_id, created_by_user_id=membership.user_id, **payload.model_dump())
    db.add(task)
    db.flush()
    record_audit(db, membership, "care.task.created", "care_task", task.id, "Synthetic care task created")
    db.commit()
    db.refresh(task)
    return _care_task_json(task)


@router.patch("/care/tasks/{task_id}")
def update_care_task(task_id: UUID, payload: CareTaskUpdate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    task = db.scalar(select(CareTask).where(CareTask.id == task_id, CareTask.organization_id == membership.organization_id))
    if task is None:
        raise HTTPException(status_code=404, detail="Care task not found")
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="Provide at least one task field to update")
    assignee_id = values.get("assigned_to_user_id")
    if assignee_id and db.scalar(select(Membership.id).where(
        Membership.user_id == assignee_id, Membership.organization_id == membership.organization_id
    )) is None:
        raise HTTPException(status_code=404, detail="Assignee is not a member of this organization")
    for field, value in values.items():
        setattr(task, field, value)
    record_audit(db, membership, "care.task.updated", "care_task", task.id, "Synthetic care task updated")
    db.commit()
    db.refresh(task)
    return _care_task_json(task)


@router.get("/appointments")
def list_appointments(patient_id: UUID | None = None, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    query = select(Appointment).where(Appointment.organization_id == membership.organization_id)
    if patient_id is not None:
        query = query.where(Appointment.patient_id == patient_id)
    rows = db.scalars(query.order_by(Appointment.scheduled_at).limit(300)).all()
    return [_appointment_json(row) for row in rows]


@router.post("/appointments", status_code=status.HTTP_201_CREATED)
def schedule_appointment(payload: AppointmentSchedule, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(
        Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id,
        Patient.status == "active",
    ))
    if patient is None:
        raise HTTPException(status_code=404, detail="Active patient not found")
    appointment = Appointment(
        organization_id=membership.organization_id, patient_id=patient.id,
        scheduled_at=payload.scheduled_at, duration_minutes=payload.duration_minutes,
        reason=payload.reason.strip(), status="scheduled", created_by_user_id=membership.user_id,
    )
    db.add(appointment)
    db.flush()
    record_audit(db, membership, "appointment.scheduled", "appointment", appointment.id, "Synthetic appointment scheduled")
    db.commit()
    db.refresh(appointment)
    return _appointment_json(appointment)


@router.patch("/appointments/{appointment_id}")
def update_appointment_status(appointment_id: UUID, payload: AppointmentStatusUpdate,
                              membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    appointment = db.scalar(select(Appointment).where(
        Appointment.id == appointment_id, Appointment.organization_id == membership.organization_id
    ))
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    transitions = {
        "requested": {"scheduled", "cancelled"},
        "scheduled": {"cancelled", "completed", "no_show"},
    }
    if payload.status not in transitions.get(appointment.status, set()):
        raise HTTPException(status_code=409, detail="Invalid appointment status transition")
    appointment.status = payload.status
    record_audit(db, membership, f"appointment.{payload.status}", "appointment", appointment.id,
                 f"Synthetic appointment status changed to {payload.status}")
    db.commit()
    db.refresh(appointment)
    return _appointment_json(appointment)


@router.get("/knowledge/documents")
def list_knowledge_documents(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.organization_id == membership.organization_id).order_by(KnowledgeDocument.created_at.desc())).all()
    return [{"id": str(r.id), "title": r.title, "source_label": r.source_label, "created_at": r.created_at} for r in rows]


@router.post("/knowledge/documents", status_code=status.HTTP_201_CREATED)
def add_knowledge_document(payload: KnowledgeDocumentCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    document = KnowledgeDocument(organization_id=membership.organization_id, **payload.model_dump())
    db.add(document)
    db.flush()
    record_audit(db, membership, "knowledge.document.added", "knowledge_document", document.id, "Organization source added for local retrieval")
    db.commit()
    db.refresh(document)
    return {"id": str(document.id), "title": document.title, "source_label": document.source_label, "simulated": True,
            "message": "Stored for organization-scoped keyword retrieval; no external embedding service is connected."}


@router.patch("/knowledge/documents/{document_id}")
def update_knowledge_document(document_id: UUID, payload: KnowledgeDocumentUpdate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    document = db.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id, KnowledgeDocument.organization_id == membership.organization_id
    ))
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="Provide at least one document field to update")
    for field, value in values.items():
        setattr(document, field, value)
    record_audit(db, membership, "knowledge.document.updated", "knowledge_document", document.id, "Organization source updated")
    db.commit()
    return {"id": str(document.id), "title": document.title, "source_label": document.source_label, "simulated": True}


@router.delete("/knowledge/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_knowledge_document(document_id: UUID, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    document = db.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id, KnowledgeDocument.organization_id == membership.organization_id
    ))
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    record_audit(db, membership, "knowledge.document.deleted", "knowledge_document", document.id, "Organization source removed")
    db.delete(document)
    db.commit()


def _source_citations(question: str, organization_id: UUID, db: Session) -> list[dict[str, object]]:
    tokenize = lambda value: re.findall(r"[a-z0-9]{3,}", value.lower())
    query_terms = set(tokenize(question))
    if not query_terms:
        return []
    documents = db.scalars(
        select(KnowledgeDocument).where(KnowledgeDocument.organization_id == organization_id)
        .order_by(KnowledgeDocument.created_at.desc()).limit(200)
    ).all()
    tokenized_documents = [(document, tokenize(f"{document.title} {document.content}")) for document in documents]
    if not tokenized_documents:
        return []
    document_frequency = {
        term: sum(term in set(tokens) for _, tokens in tokenized_documents)
        for term in query_terms
    }
    average_length = max(1.0, sum(len(tokens) for _, tokens in tokenized_documents) / len(tokenized_documents))
    scored = []
    for document, tokens in tokenized_documents:
        frequencies = {term: tokens.count(term) for term in query_terms}
        score = 0.0
        for term, frequency in frequencies.items():
            if frequency:
                inverse_frequency = math.log(1.0 + (len(documents) - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
                denominator = frequency + 1.2 * (1 - 0.75 + 0.75 * len(tokens) / average_length)
                score += inverse_frequency * frequency * 2.2 / denominator
        if score > 0:
            scored.append((score, document, sorted(term for term, frequency in frequencies.items() if frequency)))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [{
        "document_id": str(document.id), "title": document.title, "source": document.source_label,
        "matched_terms": terms, "score": round(score, 5), "excerpt": document.content[:600],
    } for score, document, terms in scored[:3]]


@router.get("/assistant/status")
def assistant_status():
    provider = assistant_provider()
    return {"provider": provider.name, "simulated": provider.simulated,
            "external_provider_enabled": not provider.simulated,
            "clinical_guidance": False, "clinician_review_required": True}


@router.post("/assistant/query")
def assistant_query(payload: AssistantQuery, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Provide a non-empty question")
    citations = _source_citations(question, membership.organization_id, db)
    provider = assistant_provider()
    answer = "No matching organization-approved source was found. No answer was generated."
    if citations:
        try:
            answer = provider.draft(question, citations)
        except AssistantProviderError:
            record_audit(db, membership, "assistant.query.provider_failed", "assistant_query", "tenant-scoped",
                         "Configured provider failed; no source content or credentials recorded")
            db.commit()
            raise HTTPException(status_code=503, detail="Configured language model is unavailable; retry later") from None
    record_audit(db, membership, "assistant.query.completed", "assistant_query", "tenant-scoped",
                 f"Provider={provider.name}; citations={len(citations)}; clinician review required")
    db.commit()
    return {"answer": answer, "citations": citations, "provider": provider.name,
            "simulated": provider.simulated, "generated": bool(citations),
            "retrieval": "tenant_scoped_bm25_extracts", "clinical_guidance": False,
            "review_required": True}


@router.post("/assistant/note-draft")
def assistant_note_draft(payload: AssistantQuery, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    question = payload.question.strip()
    citations = _source_citations(question, membership.organization_id, db)
    provider = assistant_provider()
    try:
        draft = provider.draft(question, citations)
    except AssistantProviderError:
        record_audit(db, membership, "assistant.draft.provider_failed", "clinical_draft", "tenant-scoped",
                     "Configured provider failed; no source content or credentials recorded")
        db.commit()
        raise HTTPException(status_code=503, detail="Configured language model is unavailable; retry later") from None
    record_audit(db, membership, "assistant.draft.generated", "clinical_draft", "tenant-scoped",
                 f"Provider={provider.name}; citations={len(citations)}; pending clinician review")
    db.commit()
    return {
        "draft": draft,
        "status": "draft_pending_clinician_review",
        "citations": citations,
        "provider": provider.name,
        "retrieval": "tenant_scoped_bm25_extracts",
        "simulated": provider.simulated,
        "generated": bool(citations),
        "clinical_guidance": False,
        "review_required": True,
        "message": "This is an extractive source summary, not generated clinical content. A clinician must verify the source material before use.",
    }


@router.get("/billing/summary")
def billing_summary(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(BillingEntry).where(BillingEntry.organization_id == membership.organization_id).order_by(BillingEntry.created_at.desc())).all()
    balance_due = sum(row.amount_cents for row in rows if row.status in {"simulated", "simulated_draft", "simulated_issued"})
    return {"simulated": True, "external_payment_enabled": False, "currency": "USD", "plan": "development", "balance_due_cents": balance_due,
            "entries": [{"id": str(row.id), "description": row.description, "amount_cents": row.amount_cents, "period": row.period, "status": row.status} for row in rows],
            "message": "Ledger entries are simulated; no charges are processed."}


@router.post("/billing/entries", status_code=status.HTTP_201_CREATED)
def create_billing_entry(payload: BillingEntryCreate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    entry = BillingEntry(organization_id=membership.organization_id, **payload.model_dump(), status="simulated_draft", is_simulated=True)
    db.add(entry)
    db.flush()
    record_audit(db, membership, "billing.entry.created", "billing_entry", entry.id, "Simulated ledger entry created; no charge processed")
    db.commit()
    db.refresh(entry)
    return {"id": str(entry.id), "description": entry.description, "amount_cents": entry.amount_cents, "period": entry.period,
            "status": entry.status, "simulated": True, "external_payment_enabled": False, "message": "Simulated invoice draft; no payment was charged."}


@router.patch("/billing/entries/{entry_id}")
def update_billing_entry(entry_id: UUID, payload: BillingEntryUpdate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    entry = db.scalar(select(BillingEntry).where(
        BillingEntry.id == entry_id, BillingEntry.organization_id == membership.organization_id
    ))
    if entry is None:
        raise HTTPException(status_code=404, detail="Simulated invoice not found")
    allowed = {
        "simulated": {"simulated_issued", "simulated_void"},
        "simulated_draft": {"simulated_issued", "simulated_void"},
        "simulated_issued": {"simulated_void"},
    }
    if payload.status not in allowed.get(entry.status, set()):
        raise HTTPException(status_code=409, detail="Invalid simulated invoice status transition")
    entry.status = payload.status
    record_audit(db, membership, "billing.invoice.status_changed", "billing_entry", entry.id,
                 f"Simulated invoice status changed to {payload.status}; no charge processed")
    db.commit()
    db.refresh(entry)
    return {"id": str(entry.id), "status": entry.status, "simulated": True, "external_payment_enabled": False}


@router.post("/portal/access", status_code=status.HTTP_201_CREATED)
def create_portal_link(payload: PortalLinkCreate, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(Patient.id == payload.patient_id, Patient.organization_id == membership.organization_id))
    user = db.scalar(select(User).where(User.email == payload.user_email.strip().lower(), User.is_active.is_(True)))
    if patient is None or user is None:
        raise HTTPException(status_code=404, detail="Patient or active user not found")
    if db.scalar(select(Membership.id).where(Membership.organization_id == membership.organization_id, Membership.user_id == user.id)) is None:
        raise HTTPException(status_code=404, detail="User is not a member of this organization")
    existing_link = db.scalar(select(PortalAccess).where(
        or_(PortalAccess.patient_id == patient.id, PortalAccess.user_id == user.id)
    ))
    if existing_link is not None:
        if (existing_link.patient_id == patient.id and existing_link.user_id == user.id
                and existing_link.organization_id == membership.organization_id and not existing_link.is_active):
            existing_link.is_active = True
            record_audit(db, membership, "portal.access.reactivated", "portal_access", existing_link.id,
                         "Portal link reactivated for the same patient and account")
            db.commit()
            return {"patient_id": str(patient.id), "user_id": str(user.id), "active": True, "reactivated": True}
        raise HTTPException(status_code=409, detail="Patient or user already has portal access")
    link = PortalAccess(organization_id=membership.organization_id, patient_id=patient.id, user_id=user.id)
    db.add(link)
    db.flush()
    record_audit(db, membership, "portal.access.granted", "portal_access", link.id, "Portal access linked to patient")
    db.commit()
    return {"patient_id": str(patient.id), "user_id": str(user.id), "active": True}


@router.delete("/portal/access/{patient_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_portal_link(patient_id: UUID, membership: Membership = Depends(require_roles("admin", "clinician")), db: Session = Depends(get_db)):
    link = db.scalar(select(PortalAccess).where(
        PortalAccess.patient_id == patient_id, PortalAccess.organization_id == membership.organization_id
    ))
    if link is None:
        raise HTTPException(status_code=404, detail="Portal link not found")
    if link.is_active:
        link.is_active = False
        record_audit(db, membership, "portal.access.revoked", "portal_access", link.id, "Portal access revoked")
        db.commit()


def _active_portal_patient(user: User, db: Session) -> tuple[PortalAccess, Patient]:
    link = db.scalar(select(PortalAccess).where(PortalAccess.user_id == user.id, PortalAccess.is_active.is_(True)))
    if link is None:
        raise HTTPException(status_code=403, detail="Patient portal access is not linked to this account")
    patient = db.scalar(select(Patient).where(
        Patient.id == link.patient_id, Patient.organization_id == link.organization_id
    ))
    if patient is None:
        raise HTTPException(status_code=404, detail="Linked patient is no longer available")
    return link, patient


@router.get("/portal/me")
def patient_portal_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link, patient = _active_portal_patient(user, db)
    observations = db.scalars(select(Observation).where(Observation.patient_id == patient.id, Observation.organization_id == link.organization_id).order_by(Observation.recorded_at.desc()).limit(25)).all()
    db.add(AuditEvent(organization_id=link.organization_id, actor_user_id=user.id, action="portal.patient_record.viewed",
                      resource_type="patient", resource_id=str(patient.id), details="Linked synthetic portal record viewed"))
    db.commit()
    return {"patient": patient_json(patient), "observations": [{"kind": row.kind, "value": row.value, "unit": row.unit,
            "recorded_at": row.recorded_at, "simulated": row.source == "simulated"} for row in observations],
            "synthetic_data": patient.is_synthetic, "clinical_guidance": False}


@router.get("/portal/me/care")
def patient_portal_care(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link, _patient = _active_portal_patient(user, db)
    plans = db.scalars(select(CarePlan).where(
        CarePlan.patient_id == link.patient_id, CarePlan.organization_id == link.organization_id
    ).order_by(CarePlan.created_at.desc())).all()
    tasks = db.scalars(select(CareTask).where(
        CareTask.patient_id == link.patient_id, CareTask.organization_id == link.organization_id
    ).order_by(CareTask.due_at, CareTask.created_at.desc())).all()
    db.add(AuditEvent(organization_id=link.organization_id, actor_user_id=user.id, action="portal.care.viewed",
                      resource_type="patient", resource_id=str(link.patient_id), details="Linked synthetic care plan and tasks viewed"))
    db.commit()
    return {"care_plans": [_care_plan_json(plan) for plan in plans], "tasks": [_care_task_json(task) for task in tasks],
            "patient_scope": "linked_patient_only", "synthetic": True}


@router.get("/portal/me/appointments")
def list_patient_portal_appointments(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link, _patient = _active_portal_patient(user, db)
    rows = db.scalars(select(Appointment).where(
        Appointment.patient_id == link.patient_id, Appointment.organization_id == link.organization_id
    ).order_by(Appointment.scheduled_at).limit(100)).all()
    db.add(AuditEvent(organization_id=link.organization_id, actor_user_id=user.id, action="portal.appointments.viewed",
                      resource_type="patient", resource_id=str(link.patient_id), details="Linked synthetic appointments viewed"))
    db.commit()
    return {"appointments": [_appointment_json(row) for row in rows], "patient_scope": "linked_patient_only", "synthetic": True}


@router.post("/portal/me/appointments", status_code=status.HTTP_201_CREATED)
def request_patient_portal_appointment(payload: AppointmentDetails, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link, patient = _active_portal_patient(user, db)
    if patient.status != "active":
        raise HTTPException(status_code=409, detail="Appointments can only be requested for an active linked patient")
    appointment = Appointment(
        organization_id=link.organization_id, patient_id=patient.id, scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes, reason=payload.reason.strip(), status="requested",
        created_by_user_id=user.id,
    )
    db.add(appointment)
    db.add(AuditEvent(organization_id=link.organization_id, actor_user_id=user.id, action="portal.appointment.requested",
                      resource_type="patient", resource_id=str(patient.id), details="Synthetic appointment requested for clinician review"))
    db.commit()
    db.refresh(appointment)
    return _appointment_json(appointment)


@router.post("/portal/me/appointments/{appointment_id}/cancel")
def cancel_patient_portal_appointment(appointment_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link, _patient = _active_portal_patient(user, db)
    appointment = db.scalar(select(Appointment).where(
        Appointment.id == appointment_id, Appointment.patient_id == link.patient_id,
        Appointment.organization_id == link.organization_id,
    ))
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status not in {"requested", "scheduled"}:
        raise HTTPException(status_code=409, detail="Appointment can no longer be cancelled")
    appointment.status = "cancelled"
    db.add(AuditEvent(organization_id=link.organization_id, actor_user_id=user.id, action="portal.appointment.cancelled",
                      resource_type="appointment", resource_id=str(appointment.id), details="Linked patient cancelled synthetic appointment"))
    db.commit()
    db.refresh(appointment)
    return _appointment_json(appointment)


@router.get("/ehr/mappings")
def list_ehr_mappings(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    rows = db.scalars(select(EHRMapping).where(EHRMapping.organization_id == membership.organization_id)).all()
    return [{"id": str(r.id), "resource_type": r.resource_type, "local_id": r.local_id, "external_id": r.external_id,
             "status": r.status, "simulated": r.is_simulated} for r in rows]


@router.post("/ehr/mappings", status_code=status.HTTP_201_CREATED)
def add_ehr_mapping(payload: EHRMappingCreate, membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    mapping = EHRMapping(organization_id=membership.organization_id, **payload.model_dump(), status="simulated", is_simulated=True)
    db.add(mapping)
    db.flush()
    record_audit(db, membership, "ehr.mapping.created", "ehr_mapping", mapping.id, "Simulated external resource mapping created")
    db.commit()
    db.refresh(mapping)
    return {"id": str(mapping.id), "resource_type": mapping.resource_type, "local_id": mapping.local_id,
            "external_id": mapping.external_id, "status": mapping.status, "simulated": True,
            "message": "Mapping record only; no EHR synchronization occurred."}


@router.get("/ehr/patients/{patient_id}/export-preview")
def ehr_patient_export_preview(patient_id: UUID, membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    patient = db.scalar(select(Patient).where(
        Patient.id == patient_id, Patient.organization_id == membership.organization_id
    ))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    observations = db.scalars(select(Observation).where(
        Observation.patient_id == patient.id, Observation.organization_id == membership.organization_id
    ).order_by(Observation.recorded_at.desc()).limit(200)).all()
    observations.reverse()
    return ehr_adapter.export_patient_preview(patient, observations)


@router.post("/ehr/import-preview")
def ehr_import_preview(payload: EHRImportPreview, membership: Membership = Depends(require_roles("admin"))):
    return ehr_adapter.import_patient_preview(payload.resource)


@router.get("/audit/events")
def list_audit_events(membership: Membership = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == membership.organization_id).order_by(AuditEvent.created_at.desc()).limit(500)).all()
    return [{"id": str(row.id), "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
             "action": row.action, "resource_type": row.resource_type, "resource_id": row.resource_id,
             "details": row.details, "created_at": row.created_at} for row in rows]
