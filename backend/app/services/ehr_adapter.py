"""Local FHIR-shaped preview adapter. No EHR network transport is implemented."""

from datetime import datetime
from typing import Protocol

from app.models import Observation, Patient


class EHRAdapter(Protocol):
    name: str

    def export_patient_preview(self, patient: Patient, observations: list[Observation]) -> dict[str, object]: ...

    def import_patient_preview(self, resource: dict[str, object]) -> dict[str, object]: ...


class SimulatedFHIRAdapter:
    name = "simulated_fhir_r4_preview"

    def export_patient_preview(self, patient: Patient, observations: list[Observation]) -> dict[str, object]:
        patient_resource: dict[str, object] = {
            "resourceType": "Patient",
            "id": str(patient.id),
            "active": patient.status == "active",
            "identifier": [{"system": "urn:careos:synthetic:external-id", "value": patient.external_id}],
            "name": [{"family": patient.last_name, "given": [patient.first_name]}],
            "meta": {"profile": ["http://hl7.org/fhir/StructureDefinition/Patient"]},
        }
        if patient.birth_year is not None:
            patient_resource["birthDate"] = str(patient.birth_year)
        entries: list[dict[str, object]] = [{"resource": patient_resource}]
        for observation in observations:
            effective = observation.recorded_at
            if isinstance(effective, datetime):
                effective = effective.isoformat()
            entries.append({"resource": {
                "resourceType": "Observation",
                "id": str(observation.id),
                "status": "final",
                "code": {"text": observation.kind},
                "subject": {"reference": f"Patient/{patient.id}"},
                "effectiveDateTime": effective,
                "valueQuantity": {"value": observation.value, "unit": observation.unit},
                "meta": {"profile": ["http://hl7.org/fhir/StructureDefinition/Observation"]},
            }})
        return {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": entries,
            "adapter": self.name,
            "synthetic": patient.is_synthetic,
            "external_sync_enabled": False,
        }

    def import_patient_preview(self, resource: dict[str, object]) -> dict[str, object]:
        resource_type = resource.get("resourceType")
        resource_id = resource.get("id")
        valid = resource_type == "Patient" and isinstance(resource_id, str) and bool(resource_id.strip())
        return {
            "accepted_for_mapping_preview": valid,
            "resource_type": resource_type if isinstance(resource_type, str) else None,
            "external_id": resource_id.strip() if valid else None,
            "adapter": self.name,
            "simulated": True,
            "persisted": False,
            "external_sync_enabled": False,
            "message": "Validation preview only; no resource was imported or synchronized.",
        }


ehr_adapter: EHRAdapter = SimulatedFHIRAdapter()
