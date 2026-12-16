"""Tests for the core Smart Health Passport Pydantic schema."""

import unittest
from datetime import date

from pydantic import ValidationError

from passport.schema import (
    AllergyRecord,
    ConditionRecord,
    FlaggedIssue,
    HealthPassport,
    LabResultRecord,
    MedicationRecord,
    PatientProfile,
    SourceReference,
)


class TestHealthPassportSchema(unittest.TestCase):
    def setUp(self) -> None:
        self.proof = SourceReference(
            upload_id="upload-001",
            page_or_section="page 1",
            raw_quote="Metformin 500mg twice daily",
        )

    def test_builds_and_roundtrips_valid_passport(self) -> None:
        passport = HealthPassport(
            patient_id="patient-1",
            profile=PatientProfile(
                full_name="Aarav Sharma",
                date_of_birth=date(1988, 5, 14),
                sex="male",
                blood_group="O+",
            ),
            allergies=[
                AllergyRecord(
                    substance="Penicillin",
                    reaction="Rash",
                    severity="moderate",
                    sources=[self.proof],
                )
            ],
            medications=[
                MedicationRecord(
                    name="Metformin",
                    dose="500 mg",
                    frequency="twice daily",
                    status="active",
                    start_date=date(2025, 1, 10),
                    sources=[self.proof],
                )
            ],
            lab_results=[
                LabResultRecord(
                    test_name="HbA1c",
                    value="6.8",
                    numeric_value=6.8,
                    unit="%",
                    reference_range="< 5.7",
                    test_date=date(2025, 2, 1),
                    flag="high",
                    sources=[self.proof],
                )
            ],
            conditions=[
                ConditionRecord(
                    name="Type 2 Diabetes",
                    status="active",
                    sources=[self.proof],
                )
            ],
            flagged_issues=[
                FlaggedIssue(
                    issue_type="missing_info",
                    message="Prescription date is missing on upload-002.",
                    related_records=["Atorvastatin"],
                )
            ],
        )

        raw_json = passport.model_dump_json()
        restored = HealthPassport.model_validate_json(raw_json)
        self.assertEqual(restored, passport)

    def test_rejects_medical_fact_without_source_reference(self) -> None:
        with self.assertRaises(ValidationError):
            MedicationRecord(name="Metformin", sources=[])

        with self.assertRaises(ValidationError):
            LabResultRecord(test_name="HbA1c", value="6.8", sources=[])

    def test_rejects_medication_end_date_before_start_date(self) -> None:
        with self.assertRaises(ValidationError):
            MedicationRecord(
                name="Amoxicillin",
                start_date=date(2025, 3, 10),
                end_date=date(2025, 3, 1),
                sources=[self.proof],
            )


if __name__ == "__main__":
    unittest.main()
