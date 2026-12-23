"""Pydantic data models for the Smart Health Passport master medical record."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Confidence = Literal["high", "medium", "low"]
DocumentType = Literal[
    "prescription",
    "lab_report",
    "pill_bottle",
    "clinical_note",
    "discharge_summary",
    "patient_note",
    "other",
]


class SourceReference(BaseModel):
    """Points a medical fact back to the exact upload it came from."""

    upload_id: str = Field(min_length=1)
    page_or_section: str | None = None
    raw_quote: str | None = None
    # True or False when the document has its own text to check the quote against,
    # None for photos, where no such check is possible.
    quote_found: bool | None = None


class SourcedRecord(BaseModel):
    """Shared base for medical facts that require at least one upload proof."""

    id: str = ""
    confidence: Confidence = "high"
    sources: list[SourceReference] = Field(min_length=1)


class PatientProfile(BaseModel):
    """Basic identifying details used for briefs and clinic intake forms."""

    full_name: str | None = None
    date_of_birth: date | None = None
    sex: Literal["female", "male", "other", "unknown"] = "unknown"
    blood_group: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    emergency_contact: str | None = None
    emergency_phone: str | None = None


class DocumentRecord(BaseModel):
    """One upload, summarised for the timeline."""

    upload_id: str = Field(min_length=1)
    file_name: str
    document_type: DocumentType = "other"
    document_date: date | None = None
    facility: str | None = None
    doctor: str | None = None
    patient_name: str | None = None
    advice: list[str] = Field(default_factory=list)


class AllergyRecord(SourcedRecord):
    """Known medication, food, or environmental allergy with proof."""

    substance: str = Field(min_length=1)
    reaction: str | None = None
    severity: Literal["mild", "moderate", "severe", "unknown"] = "unknown"


class MedicationRecord(SourcedRecord):
    """Single medication entry extracted from a prescription or bottle."""

    name: str = Field(min_length=1)
    generic_name: str | None = None
    # False means the ingredient was looked up or inferred, not read from the paper.
    generic_is_printed: bool = False
    dose: str | None = None
    frequency: str | None = None
    duration: str | None = None
    instructions: str | None = None
    status: Literal["active", "stopped", "unknown"] = "unknown"
    recorded_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    prescriber: str | None = None

    @model_validator(mode="after")
    def validate_date_order(self) -> "MedicationRecord":
        """Ensure end_date is not earlier than start_date when both exist."""
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date cannot be earlier than start_date")
        return self


class LabResultRecord(SourcedRecord):
    """Single lab measurement from a report, keeping raw and numeric values."""

    test_name: str = Field(min_length=1)
    value: str = Field(min_length=1)
    numeric_value: float | None = None
    unit: str | None = None
    reference_range: str | None = None
    panel: str | None = None
    specimen: str | None = None
    test_date: date | None = None
    flag: Literal["normal", "high", "low", "unknown"] = "unknown"


class ConditionRecord(SourcedRecord):
    """Diagnosed condition, symptom, or clinical note linked to an upload."""

    name: str = Field(min_length=1)
    kind: Literal["diagnosis", "symptom", "history"] = "diagnosis"
    status: Literal["active", "resolved", "suspected", "unknown"] = "unknown"
    recorded_date: date | None = None
    notes: str | None = None


class TrendPoint(BaseModel):
    date: date
    value: float
    flag: Literal["normal", "high", "low", "unknown"] = "unknown"
    record_id: str = ""


class LabTrend(BaseModel):
    """The same test measured on at least two different days."""

    test_name: str
    unit: str | None = None
    reference_range: str | None = None
    direction: Literal["rising", "falling", "steady"]
    points: list[TrendPoint] = Field(min_length=2)


class FlaggedIssue(BaseModel):
    """Potential conflict, duplicate, or missing detail spotted by the Organizer."""

    # Built from the facts involved, so the same problem keeps the same ID when
    # the passport is rebuilt and an answer given by the patient still applies.
    id: str = ""
    issue_type: Literal[
        "duplicate",
        "dose_conflict",
        "missing_info",
        "allergy_risk",
        "identity_mismatch",
        "unclear_reading",
        "other",
    ]
    severity: Literal["info", "warning", "critical"] = "warning"
    message: str = Field(min_length=1)
    related_records: list[str] = Field(default_factory=list)
    resolved: bool = False
    resolution_note: str | None = None


class HealthPassport(BaseModel):
    """Master health profile combining verified records and flagged issues."""

    patient_id: str = Field(min_length=1)
    profile: PatientProfile = Field(default_factory=PatientProfile)
    documents: list[DocumentRecord] = Field(default_factory=list)
    allergies: list[AllergyRecord] = Field(default_factory=list)
    medications: list[MedicationRecord] = Field(default_factory=list)
    lab_results: list[LabResultRecord] = Field(default_factory=list)
    conditions: list[ConditionRecord] = Field(default_factory=list)
    trends: list[LabTrend] = Field(default_factory=list)
    flagged_issues: list[FlaggedIssue] = Field(default_factory=list)
