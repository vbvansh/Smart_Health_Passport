"""Tests for turning files into pages."""

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from passport.documents import MAX_SIDE, UnreadableFile, count_pages, load_page, sniff_media_type


def picture(kind: str, size: tuple[int, int] = (60, 40), **options) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, kind, **options)
    return buffer.getvalue()


class TestDocuments(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, name: str, content: bytes) -> Path:
        path = self.folder / name
        path.write_bytes(content)
        return path

    def test_file_type_comes_from_the_content(self) -> None:
        self.assertEqual(sniff_media_type(picture("JPEG")), "image/jpeg")
        self.assertEqual(sniff_media_type(picture("PNG")), "image/png")
        self.assertEqual(sniff_media_type(picture("WEBP")), "image/webp")
        self.assertEqual(sniff_media_type(picture("PDF")), "application/pdf")
        self.assertEqual(sniff_media_type("Allergic to penicillin".encode()), "text/plain")
        self.assertIsNone(sniff_media_type(b"MZ\x90\x00\x03\x00\x00\x00\xff\xff"))

    def test_large_photo_is_shrunk_and_turned_upright(self) -> None:
        sideways = Image.Exif()
        sideways[0x0112] = 6
        path = self.write("a.jpg", picture("JPEG", (4000, 3000), exif=sideways))
        with Image.open(io.BytesIO(load_page(path, "image/jpeg").image)) as result:
            self.assertEqual(result.size, (1500, MAX_SIDE))

    def test_pdf_pages_are_counted_and_loaded_separately(self) -> None:
        pages = [Image.new("RGB", (200, 300), colour) for colour in ("white", "black")]
        buffer = io.BytesIO()
        pages[0].save(buffer, "PDF", save_all=True, append_images=pages[1:])
        path = self.write("a.pdf", buffer.getvalue())
        self.assertEqual(count_pages(path, "application/pdf"), 2)
        second = load_page(path, "application/pdf", 2)
        self.assertEqual(second.number, 2)
        self.assertIsNone(second.text)
        with Image.open(io.BytesIO(second.image)) as result:
            self.assertLess(result.getpixel((5, 5))[0], 10)
        with self.assertRaises(UnreadableFile):
            load_page(path, "application/pdf", 3)

    def test_broken_files_give_a_clear_error(self) -> None:
        with self.assertRaises(UnreadableFile):
            load_page(self.write("a.jpg", b"\xff\xd8\xff broken"), "image/jpeg")
        with self.assertRaises(UnreadableFile):
            count_pages(self.write("a.pdf", b"%PDF-1.4 broken"), "application/pdf")


if __name__ == "__main__":
    unittest.main()
