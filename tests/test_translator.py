"""Tests for the checks around the AI's explanations, and for the Doctor Brief."""

import unittest
from datetime import date

from passport.ai import AIUnavailable
from passport.organizer import PageResult, organize
from passport.schema import PatientProfile
from passport.translator import (
    LIMITS,
    BriefSummary,
    PlainItem,
    PlainSummary,
    build_brief,
    explain,
    facts_as_text,
    find_unsupported,
    summarise_for_doctor,
)
from tests.fakes import FakeAI, allergy, condition, lab, medicine, reading

TODAY = date(2026, 6, 30)
PASSPORT = organize(
    "p1",
    [
        PageResult(upload_id="a", file_name="a.jpg", reading=reading(
            document_date="2026-01-10", patient_name="Meera Iyer", patient_phone="98450 12345",
            medications=[medicine("Metformin", "500 mg", "1-0-1"), medicine("Azithromycin", "500 mg", "OD", duration="3 days")],
            allergies=[allergy("Penicillin", reaction="rash")], conditions=[condition("Type 2 diabetes")],
            lab_results=[lab("HbA1c", "8.1", "%", reference_range="4.0-5.6")])),
        PageResult(upload_id="b", file_name="b.jpg", reading=reading(
            document_date="2026-05-10", lab_results=[lab("HbA1c", "7.2", "%", reference_range="4.0-5.6")])),
        PageResult(upload_id="c", file_name="scan of Ravi.jpg", reading=reading(document_date="2026-05-10", patient_name="Ravi Kumar")),
        PageResult(upload_id="d", file_name="meera slip.jpg", reading=reading(medications=[medicine("Folvite", "5 mg", "OD")])),
    ],
    edits=PatientProfile(date_of_birth=date(1970, 3, 1), address="12 Lake Road"),
    today=TODAY,
)  # fmt: skip


def summary(text: str) -> PlainSummary:
    return PlainSummary(overview=text, medicines=[], results=[PlainItem(title="HbA1c", explanation="ok")], questions_for_doctor=[])


class TestExplanations(unittest.TestCase):
    def test_identity_is_never_sent_to_the_ai(self) -> None:
        facts = facts_as_text(PASSPORT, TODAY)
        for private in ("meera", "iyer", "98450", "lake road", "1970", "ravi", "kumar"):
            self.assertNotIn(private, facts.casefold())
        self.assertIn("56 years", facts)

    def test_finished_courses_are_not_called_current(self) -> None:
        self.assertNotIn("Azithromycin", facts_as_text(PASSPORT, TODAY))

    def test_checker_finds_invented_facts_and_orders(self) -> None:
        facts = facts_as_text(PASSPORT, TODAY)
        self.assertEqual(find_unsupported("Your HbA1c fell from 8.1 to 7.2. You take 1 medicine 2 times a day.", facts), [])
        self.assertIn("9.4", find_unsupported("Your HbA1c is 9.4.", facts)[0])
        self.assertIn("warfarin", find_unsupported("You also take warfarin.", facts)[0])
        self.assertIn("aspirin", find_unsupported("You also take aspirin.", facts)[0])
        self.assertEqual(len(find_unsupported("You should stop your metformin.", facts)), 1)
        self.assertEqual(find_unsupported("आपका HbA1c ७.२ है", facts), [])

    def test_rejected_answer_is_asked_again_with_the_reason(self) -> None:
        ai = FakeAI(summary("Your HbA1c is 9.4."), summary("Your HbA1c is 7.2."))
        self.assertEqual(explain(ai, PASSPORT, today=TODAY).overview, "Your HbA1c is 7.2.")
        self.assertIn("9.4", ai.calls[1]["rules"])

    def test_plain_version_is_used_if_the_ai_keeps_failing_or_is_off(self) -> None:
        stubborn = FakeAI(summary("It is 9.4."), summary("It is 9.4."))
        self.assertIn("2 current medicines", explain(stubborn, PASSPORT, today=TODAY).overview)
        off = FakeAI(AIUnavailable("off"))
        self.assertIn("Type 2 diabetes", summarise_for_doctor(off, PASSPORT, TODAY))

    def test_language_is_passed_on(self) -> None:
        ai = FakeAI(summary("ठीक है"))
        explain(ai, PASSPORT, "hi", TODAY)
        self.assertIn("in Hindi", ai.calls[0]["rules"])


class TestBrief(unittest.TestCase):
    def test_brief_lists_the_essentials(self) -> None:
        text = summarise_for_doctor(FakeAI(BriefSummary(summary="56-year-old with type 2 diabetes.")), PASSPORT, TODAY)
        brief = build_brief(PASSPORT, text, TODAY)
        self.assertEqual([a.text for a in brief.allergies], ["Penicillin"])
        self.assertEqual([m.text for m in brief.medicines], ["Metformin", "Folvite"])
        self.assertEqual(brief.results[0].text, "HbA1c: 7.2 %")
        self.assertNotIn("Ravi", brief.model_dump_json())
        self.assertIn("8.1 → 7.2", brief.trends[0].text)

    def test_long_lists_are_cut_and_the_cut_is_shown(self) -> None:
        many = [medicine(f"Medicine{chr(97 + i)}", "5 mg", "OD") for i in range(LIMITS["medicines"] + 3)]
        passport = organize("p", [PageResult(upload_id="a", file_name="a", reading=reading(document_date="2026-06-01", medications=many))])
        brief = build_brief(passport, "x")
        self.assertEqual((len(brief.medicines), brief.more), (LIMITS["medicines"], {"medicines": 3}))


if __name__ == "__main__":
    unittest.main()
