"""Local storage: original files go in a folder, everything else in one SQLite file.

The rest of the project only talks to `PassportStore`, never to SQLite directly,
so the database can be swapped later without touching the agents.
"""

import hashlib
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (patient_id, sha256)
);
"""

EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/webm": ".webm",
}


class UnknownUpload(LookupError):
    """Raised when an upload ID does not exist for this patient."""


class Upload(BaseModel):
    """The register entry for one original file."""

    id: str
    patient_id: str
    file_name: str
    media_type: str
    stored_name: str
    size: int
    created_at: datetime


class PassportStore:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.uploads_folder = self.folder / "uploads"
        self.uploads_folder.mkdir(parents=True, exist_ok=True)
        self.database = self.folder / "passport.db"
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a short-lived connection that saves on success and undoes on error."""
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- Original files -------------------------------------------------

    def save_upload(
        self, patient_id: str, file_name: str, media_type: str, content: bytes
    ) -> Upload:
        """Keep the original file. The same file twice returns the first upload."""
        if not content:
            raise ValueError("The file is empty")
        if media_type not in EXTENSIONS:
            raise ValueError(f"Unsupported file type: {media_type}")

        digest = hashlib.sha256(content).hexdigest()
        upload_id = uuid.uuid4().hex
        # The name on disk is ours, never the visitor's, so it cannot escape the folder.
        stored_name = upload_id + EXTENSIONS[media_type]
        (self.uploads_folder / stored_name).write_bytes(content)

        with self._connect() as db:
            added = db.execute(
                "INSERT OR IGNORE INTO uploads VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    upload_id,
                    patient_id,
                    Path(file_name.replace("\\", "/")).name or "upload",
                    media_type,
                    stored_name,
                    digest,
                    len(content),
                    datetime.now(UTC).isoformat(),
                ),
            ).rowcount
            row = db.execute(
                "SELECT * FROM uploads WHERE patient_id = ? AND sha256 = ?",
                (patient_id, digest),
            ).fetchone()
        if not added:
            (self.uploads_folder / stored_name).unlink()
        return Upload(**dict(row))

    def get_upload(self, patient_id: str, upload_id: str) -> Upload:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM uploads WHERE patient_id = ? AND id = ?",
                (patient_id, upload_id),
            ).fetchone()
        if row is None:
            raise UnknownUpload(f"No upload {upload_id!r} for this patient")
        return Upload(**dict(row))

    def list_uploads(self, patient_id: str) -> list[Upload]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM uploads WHERE patient_id = ? ORDER BY created_at, rowid",
                (patient_id,),
            ).fetchall()
        return [Upload(**dict(row)) for row in rows]

    def upload_path(self, upload: Upload) -> Path:
        return self.uploads_folder / upload.stored_name

    def delete_upload(self, patient_id: str, upload_id: str) -> None:
        upload = self.get_upload(patient_id, upload_id)
        with self._connect() as db:
            db.execute("DELETE FROM uploads WHERE id = ?", (upload.id,))
        self.upload_path(upload).unlink(missing_ok=True)
