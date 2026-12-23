"""Tests for deciding what goes into each box of a form."""

import unittest
from datetime import date

from passport.forms import FormField, _Match, _Matches, fill_form, what_it_asks
from passport.organizer import PageResult, organize
from passport.schema import PatientProfile
from tests.fakes import FakeAI, allergy, condition, medicine, reading

TODAY = date(2026, 6, 30)
PASSPORT = organize(
    "p1",
    [PageResult(upload_id="a", file_name="a.jpg", reading=reading(
        document_date="2026-06-01", patient_name="Meera Lakshmi Iyer", patient_blood_group="B+", patient_sex="female",
        medications=[medicine("Metformin", "500 mg", "1-0-1"), medicine("Metformin", "1000 mg", "1-0-1"), medicine("Telma 40", None, "OD")],
        allergies=[allergy("Penicillin", reaction="rash")],
        conditions=[condition("Type 2 diabetes"), condition("Father had a heart attack", kind="history"),
                    condition("Gall bladder removed in 2011", kind="history"), condition("Dyslipidemia"),
                    condition("Smoked until 2010", kind="history")]))],
    edits=PatientProfile(date_of_birth=date(1972, 4, 12), emergency_contact="Suresh Iyer (husband)", emergency_phone="98450"),
    today=TODAY,
)  # fmt: skip


def box(label: str, kind: str = "text", *options: str) -> FormField:
    return FormField(key=label, label=label, kind=kind, options=list(options))


def answer(label: str, kind: str = "text", *options: str, ai=None):
    return fill_form([box(label, kind, *options)], PASSPORT, TODAY, ai)[0]


class TestForms(unittest.TestCase):
    def test_labels(self) -> None:
        for label, asks in {
            "Patient's Full Name *": "full_name", "Surname": "last_name", "D.O.B": "date_of_birth", "Mobile No.": "phone",
            "Emergency contact phone": "emergency_phone", "Relationship to patient": "emergency_relation",
            "Name of person to contact in an emergency": "emergency_contact", "Do you have any allergies?": "has_allergies",
            "List your drug allergies": "allergies", "Current medications and doses": "medicines",
            "Family medical history": "family_history", "Previous surgeries": "past_history", "Insurance provider": "unknown",
            "Pharmacy name": "unknown", "Reason for today's visit": "reason_for_visit", "Patient signature": "private",
            "Postal address": "address", "Blood Group": "blood_group",
        }.items():  # fmt: skip
            self.assertEqual(what_it_asks(box(label)), asks, label)

    def test_simple_facts_are_copied(self) -> None:
        self.assertEqual([answer(x).value for x in ("First name", "Middle name", "Last name", "Age", "Date of birth")],
                         ["Meera", "Lakshmi", "Iyer", "54", "1972-04-12"])
        self.assertEqual(answer("Emergency contact name").value, "Suresh Iyer")
        self.assertEqual(answer("Emergency contact relationship").value, "husband")

    def test_choices_use_the_forms_own_words(self) -> None:
        self.assertEqual(answer("Gender", "radio", "M", "F", "Other").value, "F")
        self.assertEqual(answer("Blood group", "select", "", "A Positive", "B Negative", "B Positive").value, "B Positive")
        self.assertEqual(answer("Any known allergies?", "radio", "Yes", "No").value, "Yes")
        self.assertEqual(answer("Blood group", "select", "A", "B", "AB").status, "missing")

    def test_open_questions_are_marked_in_the_medicine_list(self) -> None:
        result = answer("Current medications", "textarea")
        self.assertEqual(result.status, "check")
        self.assertEqual(result.value.count("to be confirmed"), 2)
        self.assertIn("Telma 40 - OD", result.value.splitlines())

    def test_family_and_personal_history_stay_apart(self) -> None:
        self.assertEqual(answer("Family history", "textarea").value, "Father had a heart attack")
        self.assertEqual(answer("Past surgeries", "textarea").value, "Gall bladder removed in 2011")

    def test_tick_boxes_are_only_ticked_never_denied(self) -> None:
        self.assertIs(answer("Diabetes", "checkbox").value, True)
        self.assertIs(answer("High cholesterol", "checkbox").value, True)
        heart = answer("Heart disease", "checkbox")
        self.assertEqual((heart.value, heart.status), (None, "missing"))

    def test_signature_consent_and_reason_are_left_to_the_patient(self) -> None:
        self.assertEqual(answer("I agree to the privacy policy", "checkbox").status, "yours")
        self.assertEqual(answer("Signature").status, "yours")
        self.assertEqual(answer("Reason for visit", "textarea").status, "yours")

    def test_ai_may_only_point_to_a_field_not_write_an_answer(self) -> None:
        label = "What should we call you?"
        ai = FakeAI(_Matches(matches=[_Match(key=label, asks="first_name"), _Match(key="invented box", asks="phone")]))
        result = fill_form([box(label)], PASSPORT, TODAY, ai)
        self.assertEqual([a.value for a in result], ["Meera"])
        self.assertNotIn("Meera", ai.calls[0]["text"] + ai.calls[0]["rules"])

    def test_ai_is_not_called_when_the_rules_are_enough(self) -> None:
        self.assertEqual(answer("Full name", ai=FakeAI()).value, "Meera Lakshmi Iyer")


if __name__ == "__main__":
    unittest.main()
