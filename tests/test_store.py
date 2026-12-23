"""Tests for local storage. Every test uses its own throwaway folder."""

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from passport.organizer import Decision, PageResult
from passport.schema import PatientProfile
from passport.store import PassportStore, UnknownUpload
from tests.fakes import medicine, reading


class StoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.store = PassportStore(folder.name)


class TestUploads(StoreTestCase):
    def test_file_comes_back_unchanged_even_after_a_restart(self) -> None:
        content = bytes(range(256)) * 10
        saved = self.store.save_upload("p1", "prescription.jpg", "image/jpeg", content)

        reopened = PassportStore(self.folder)
        found = reopened.get_upload("p1", saved.id)
        self.assertEqual(found, saved)
        self.assertEqual(reopened.upload_path(found).read_bytes(), content)

    def test_same_name_with_different_content_keeps_both(self) -> None:
        first = self.store.save_upload("p1", "photo.jpg", "image/jpeg", b"one")
        second = self.store.save_upload("p1", "photo.jpg", "image/jpeg", b"two")
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(self.store.upload_path(first).read_bytes(), b"one")
        self.assertEqual(self.store.upload_path(second).read_bytes(), b"two")

    def test_same_file_twice_is_stored_once(self) -> None:
        first = self.store.save_upload("p1", "a.jpg", "image/jpeg", b"same")
        again = self.store.save_upload("p1", "b.jpg", "image/jpeg", b"same")
        self.assertEqual(first.id, again.id)
        self.assertEqual(len(list(self.store.uploads_folder.iterdir())), 1)

    def test_one_patient_cannot_open_another_patients_file(self) -> None:
        saved = self.store.save_upload("p1", "a.txt", "text/plain", b"private")
        with self.assertRaises(UnknownUpload):
            self.store.get_upload("p2", saved.id)
        self.assertEqual(self.store.list_uploads("p2"), [])

    def test_unsafe_names_stay_inside_the_uploads_folder(self) -> None:
        saved = self.store.save_upload("p1", "..\\..\\evil/../x.txt", "text/plain", b"hi")
        self.assertEqual(saved.file_name, "x.txt")
        self.assertEqual(self.store.upload_path(saved).parent, self.store.uploads_folder)

    def test_rejects_empty_files_and_unknown_types(self) -> None:
        with self.assertRaises(ValueError):
            self.store.save_upload("p1", "a.txt", "text/plain", b"")
        with self.assertRaises(ValueError):
            self.store.save_upload("p1", "a.exe", "application/x-msdownload", b"MZ")

    def test_delete_removes_the_file_and_the_record(self) -> None:
        saved = self.store.save_upload("p1", "a.txt", "text/plain", b"hi")
        self.store.delete_upload("p1", saved.id)
        self.assertFalse(self.store.upload_path(saved).exists())
        with self.assertRaises(UnknownUpload):
            self.store.get_upload("p1", saved.id)


class TestPatientData(StoreTestCase):
    def test_readings_belong_to_their_paper_and_disappear_with_it(self) -> None:
        upload = self.store.save_upload("p1", "a.txt", "text/plain", b"hi")
        result = PageResult(upload_id=upload.id, file_name="a.txt", reading=reading(medications=[medicine("Metformin")]))
        self.store.save_readings("p1", [result])
        self.assertEqual(self.store.load_readings("p1"), [result])
        self.assertEqual(self.store.load_readings("p2"), [])
        self.store.delete_upload("p1", upload.id)
        self.assertEqual(self.store.load_readings("p1"), [])

    def test_nobody_can_write_readings_into_another_patients_paper(self) -> None:
        upload = self.store.save_upload("p1", "a.txt", "text/plain", b"hi")
        self.store.save_readings("p2", [PageResult(upload_id=upload.id, file_name="a.txt")])
        self.assertEqual(self.store.load_readings("p1"), [])

    def test_edits_and_decisions_are_remembered_and_can_be_undone(self) -> None:
        self.store.save_edits("p1", PatientProfile(phone="123"))
        self.store.save_decision("p1", "issue-1", Decision(note="ok", keep="med-1"))
        self.assertEqual(self.store.load_edits("p1").phone, "123")
        self.assertEqual(self.store.load_decisions("p1")["issue-1"].keep, "med-1")
        self.store.save_decision("p1", "issue-1", None)
        self.assertEqual(self.store.load_decisions("p1"), {})

    def test_text_is_only_reused_for_the_same_facts(self) -> None:
        self.store.save_text("p1", "brief", "facts-1", {"summary": "x"})
        self.assertEqual(self.store.load_text("p1", "brief", "facts-1"), {"summary": "x"})
        self.assertIsNone(self.store.load_text("p1", "brief", "facts-2"))

    def test_share_links_expire_and_a_new_one_replaces_the_old(self) -> None:
        first, _ = self.store.create_share("p1")
        self.assertEqual(self.store.open_share(first), "p1")
        second, _ = self.store.create_share("p1")
        self.assertIsNone(self.store.open_share(first))
        self.assertNotIn(second.encode(), self.store.database.read_bytes())
        expired, _ = self.store.create_share("p2", hours=-1)
        self.assertIsNone(self.store.open_share(expired))
        self.store.delete_shares("p1")
        self.assertIsNone(self.store.open_share(second))

    def test_daily_limits(self) -> None:
        self.assertIsNone(self.store.use(3, {"everyone": 5, "p1": 4}))
        self.assertEqual(self.store.use(2, {"everyone": 5, "p1": 4}), "p1")
        self.assertIsNone(self.store.use(2, {"everyone": 5, "p2": 4}))
        self.assertEqual(self.store.use(1, {"everyone": 5, "p3": 4}), "everyone")

    def test_erasing_removes_everything_of_one_patient_only(self) -> None:
        for patient in ("p1", "p2"):
            self.store.ensure_patient(patient)
            self.store.save_upload(patient, "a.txt", "text/plain", b"hi")
            self.store.save_decision(patient, "i", Decision())
        self.store.erase_patient("p1")
        self.assertEqual((self.store.list_uploads("p1"), self.store.load_decisions("p1")), ([], {}))
        self.assertEqual(len(self.store.list_uploads("p2")), 1)
        self.assertEqual(len(list(self.store.uploads_folder.iterdir())), 1)

    def test_old_visitors_are_erased(self) -> None:
        self.store.ensure_patient("p1")
        self.store.save_upload("p1", "a.txt", "text/plain", b"hi")
        self.assertEqual(self.store.erase_older_than(24), 0)
        tomorrow = datetime.now(UTC) + timedelta(hours=25)
        with mock.patch("passport.store.datetime", wraps=datetime) as clock:
            clock.now.return_value = tomorrow
            self.assertEqual(self.store.erase_older_than(24), 1)
        self.assertEqual(self.store.list_uploads("p1"), [])


if __name__ == "__main__":
    unittest.main()
