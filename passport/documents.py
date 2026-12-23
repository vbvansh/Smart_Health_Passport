"""Turns an uploaded file into pages the Reader can look at.

Every page becomes a picture, some text, or both. A scanned PDF only has a
picture. A digital PDF has both, which later lets us check the AI's quotes.
"""

import io
import threading
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PAGES = 15
MAX_SIDE = 2000  # Pixels. Enough for small print, without paying for detail we cannot use.
Image.MAX_IMAGE_PIXELS = 60_000_000  # Refuse pictures built to exhaust memory.

# The PDF library is not safe to use from two threads at once.
_pdf_lock = threading.Lock()


class UnreadableFile(ValueError):
    """Raised when a file cannot be opened. The message is safe to show to people."""


@dataclass(frozen=True)
class Page:
    number: int
    image: bytes | None = None  # JPEG
    text: str | None = None


def sniff_media_type(content: bytes) -> str | None:
    """Work out the real file type from its first bytes, ignoring its name."""
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if b"%PDF-" in content[:1024]:
        return "application/pdf"
    if content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return "audio/wav"
    if content[4:8] == b"ftyp" and content[8:11] in (b"M4A", b"mp4", b"iso", b"M4B"):
        return "audio/mp4"
    if content.startswith(b"\x1aE\xdf\xa3"):
        return "audio/webm"
    if content.startswith(b"ID3") or content[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "text/plain" if text.strip() and "\x00" not in text else None


def _to_jpeg(picture: Image.Image) -> bytes:
    picture = ImageOps.exif_transpose(picture)  # Phones store "sideways" as a note.
    if picture.mode in ("RGBA", "LA", "P"):
        picture = picture.convert("RGBA")
        white = Image.new("RGBA", picture.size, "white")
        picture = Image.alpha_composite(white, picture)
    picture = picture.convert("RGB")
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    picture.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def _pdf_page(document: pdfium.PdfDocument, index: int) -> Page:
    page = document[index]
    scale = min(MAX_SIDE / max(page.get_size()), 4)
    text = page.get_textpage().get_text_range().strip()
    # A few stray characters are usually a scanner's watermark, not real text.
    return Page(index + 1, _to_jpeg(page.render(scale=scale).to_pil()), text if len(text) > 40 else None)


def count_pages(path: Path, media_type: str) -> int:
    if media_type != "application/pdf":
        return 1
    try:
        with _pdf_lock, pdfium.PdfDocument(path) as document:
            return min(len(document), MAX_PAGES)
    except pdfium.PdfiumError as error:
        raise UnreadableFile("This PDF is damaged or protected by a password.") from error


def load_page(path: Path, media_type: str, number: int = 1) -> Page:
    """Load one page. Page numbers start at 1."""
    if media_type == "text/plain":
        return Page(1, text=path.read_text("utf-8").strip())
    if media_type == "application/pdf":
        try:
            with _pdf_lock, pdfium.PdfDocument(path) as document:
                if not 1 <= number <= min(len(document), MAX_PAGES):
                    raise UnreadableFile(f"This PDF has no page {number}.")
                return _pdf_page(document, number - 1)
        except pdfium.PdfiumError as error:
            raise UnreadableFile("This PDF is damaged or protected by a password.") from error
    try:
        with Image.open(path) as picture:
            # Lets a 48-megapixel phone photo open at a smaller size, using far less memory.
            picture.draft("RGB", (MAX_SIDE, MAX_SIDE))
            return Page(1, _to_jpeg(picture))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise UnreadableFile("This picture could not be opened.") from error
