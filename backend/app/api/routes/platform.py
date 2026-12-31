from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_membership, require_roles
from app.db.session import get_db
from app.models import IntegrationConnection, Membership, Observation, Patient

router = APIRouter(tags=["platform"])


class PatientCreate(BaseModel):
    external_id: str = Field(min_length=1, max_length=80)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    birth_year: int | None = Field(default=None, ge=1900, le=2100)


class ObservationCreate(BaseModel):
    patient_id: UUID
    kind: str = Field(min_length=1, max_length=40)
    value: float
    unit: str = Field(min_length=1, max_length=20)


class IntegrationCreate(BaseModel):
    category: str = Field(pattern="^(ehr|device|voice|billing|knowledge)$")
    provider: str = Field(min_length=1, max_length=80)


def patient_json(row: Patient) -> dict:
    return {"id": str(row.id), "external_id": row.external_id, "first_name": row.first_name,
            "last_name": row.last_name, "birth_year": row.birth_year, "status": row.status,
            "is_synthetic": row.is_synthetic, "created_at": row.created_at}


@router.get("/workspace")
def workspace(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    patients = db.scalar(select(func.count(Patient.id)).where(Patient.organization_id == membership.organization_id)) or 0
    return {"organization_id": str(membership.organization_id), "role": membership.role,
            "patient_count": patients, "data_notice": "Use synthetic data only. No clinical service is connected."}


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
    db.commit()
    db.refresh(row)
    return patient_json(row)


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
    return {"id": str(row.id), "patient_id": str(row.patient_id), "kind": row.kind, "value": row.value, "unit": row.unit, "source": row.source, "recorded_at": row.recorded_at}


@router.get("/analytics/summary")
def analytics_summary(membership: Membership = Depends(get_membership), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Patient.id)).where(Patient.organization_id == membership.organization_id)) or 0
    obs = db.scalar(select(func.count(Observation.id)).where(Observation.organization_id == membership.organization_id)) or 0
    return {"simulated": True, "clinical_decision_support": False, "patients": total, "observations": obs,
            "alerts": 0, "message": "Operational counts only; no predictive or clinical model is configured."}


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
    return {"available": False, "simulated": True, "message": "Voice agent provider is not connected."}


@router.post("/assistant/query")
def assistant_query(payload: dict, membership: Membership = Depends(get_membership)):
    question = str(payload.get("question", "")).strip()
    if not question or len(question) > 2000:
        raise HTTPException(status_code=422, detail="Provide a question of up to 2000 characters")
    return {"answer": "The clinical knowledge service is not configured. No clinical answer was generated.",
            "citations": [], "simulated": True, "clinical_guidance": False}


@router.get("/billing/summary")
def billing_summary(membership: Membership = Depends(get_membership)):
    return {"simulated": True, "currency": "USD", "plan": "development", "balance_due": 0,
            "message": "Billing provider is not connected; no charges are processed."}


@router.get("/portal/me")
def patient_portal_status(membership: Membership = Depends(get_membership)):
    return {"available": False, "message": "Patient identity and portal access have not been configured."}
