"""Tests for local storage. Every test uses its own throwaway folder."""

import tempfile
import unittest

from passport.store import PassportStore, UnknownUpload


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


if __name__ == "__main__":
    unittest.main()
