"""Tests for the service behind the website, with a fake AI."""

from unittest import mock

from passport.ai import AIUnavailable
from passport.organizer import Decision
from passport.schema import PatientProfile
from passport.service import NotAllowed, PassportService
from passport.store import UnknownUpload
from passport.translator import BriefSummary, PlainSummary
from tests.fakes import FakeAI, medicine, reading
from tests.test_store import StoreTestCase

GOOD = reading(document_date="2026-01-10", medications=[medicine("Metformin", "500 mg", "BD")])
WORDS = PlainSummary(overview="All listed.", medicines=[], results=[], questions_for_doctor=[])


class TestService(StoreTestCase):
    def service(self, *answers) -> PassportService:
        self.ai = FakeAI(*answers)
        return PassportService(self.store, self.ai)

    def test_note_becomes_a_passport_and_is_paid_for_once(self) -> None:
        service = self.service(GOOD)
        service.add_note("p1", "Metformin 500 mg BD")
        job = service.start_reading("p1", wait=True)
        self.assertEqual((job.state, job.done, job.total), ("done", 1, 1))
        self.assertEqual(service.passport("p1").medications[0].name, "Metformin")
        self.assertEqual(service.start_reading("p1", wait=True).total, 0)
        self.assertEqual(len(self.ai.calls), 1)

    def test_removing_a_paper_removes_its_facts(self) -> None:
        service = self.service(GOOD)
        upload = service.add_note("p1", "Metformin 500 mg BD")
        service.start_reading("p1", wait=True)
        service.remove_file("p1", upload.id)
        self.assertEqual(service.passport("p1").medications, [])

    def test_failed_page_is_reported_and_tried_again_next_time(self) -> None:
        service = self.service(AIUnavailable("The AI is busy."), GOOD)
        service.add_note("p1", "Metformin 500 mg BD")
        service.start_reading("p1", wait=True)
        self.assertIn("The AI is busy.", service.passport("p1").flagged_issues[0].message)
        service.start_reading("p1", wait=True)
        self.assertEqual(service.passport("p1").flagged_issues, [])

    def test_wrong_files_are_refused_with_a_clear_reason(self) -> None:
        service = self.service()
        with self.assertRaisesRegex(NotAllowed, "photo"):
            service.add_file("p1", "virus.pdf", b"MZ\x90\x00\xff\xfe")
        with self.assertRaisesRegex(NotAllowed, "10 MB"):
            service.add_file("p1", "big.txt", b"a" * 10_000_001)
        with self.assertRaisesRegex(NotAllowed, "empty"):
            service.add_note("p1", "   ")

    def test_daily_limit_protects_the_ai_bill(self) -> None:
        service = self.service(GOOD, GOOD)
        service.pages_per_visitor = 1
        service.add_note("p1", "Metformin 500 mg BD")
        service.add_note("p1", "another note")
        with self.assertRaisesRegex(NotAllowed, "pages a day"):
            service.start_reading("p1", wait=True)
        self.assertEqual(self.ai.calls, [])

    def test_ai_texts_are_saved_until_the_facts_change(self) -> None:
        service = self.service(GOOD, WORDS, BriefSummary(summary="Short."), WORDS)
        service.add_note("p1", "Metformin 500 mg BD")
        service.start_reading("p1", wait=True)
        service.explanation("p1")
        service.explanation("p1")
        self.assertEqual(service.brief("p1").summary, "Short.")
        service.edit_profile("p1", PatientProfile(full_name="Meera"))  # A name does not change the facts.
        service.explanation("p1")
        self.assertEqual(len(self.ai.calls), 3)
        service.edit_profile("p1", PatientProfile(sex="female"))
        service.explanation("p1")
        self.assertEqual(len(self.ai.calls), 4)

    def test_voice_note_is_transcribed_once(self) -> None:
        service = self.service(GOOD)
        self.ai.transcribe = mock.Mock(return_value="Metformin 500 mg BD")
        upload = service.add_file("p1", "voice.webm", b"\x1aE\xdf\xa3 sound")
        service.start_reading("p1", wait=True)
        self.assertEqual(service.open_page("p1", upload, 1).text, "Metformin 500 mg BD")
        self.ai.transcribe.assert_called_once()

    def test_sample_patients_work_without_any_ai(self) -> None:
        service = self.service()
        for name in ("meera", "daniel"):
            passport = service.load_sample("p1", name)
            self.assertIn("allergy_risk", [i.issue_type for i in passport.flagged_issues])
            self.assertTrue(service.brief("p1").alerts)
            self.assertTrue(service.explanation("p1", "hi").overview)
            paper = passport.medications[0].sources[0].upload_id
            self.assertIsNotNone(service.open_page("p1", self.store.get_upload("p1", paper), 1).image)
        self.assertEqual(self.ai.calls, [])
        with self.assertRaises(NotAllowed):
            service.add_note("p1", "hello")
        with self.assertRaises(NotAllowed):
            service.load_sample("p1", "../secrets")

    def test_decision_on_an_unknown_issue_is_refused(self) -> None:
        with self.assertRaises(NotAllowed):
            self.service().decide("p1", "issue-x", Decision())

    def test_erase_leaves_nothing(self) -> None:
        service = self.service()
        passport = service.load_sample("p1", "meera")
        service.erase("p1")
        self.assertEqual(service.passport("p1").documents, [])
        with self.assertRaises(UnknownUpload):
            self.store.get_upload("p1", passport.documents[0].upload_id)
        self.assertEqual(list(self.store.uploads_folder.iterdir()), [])


del StoreTestCase
