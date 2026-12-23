"""Local storage: original files go in a folder, everything else in one SQLite file.

The rest of the project only talks to `PassportStore`, never to SQLite directly,
so the database can be swapped later without touching the agents.
"""

import hashlib
import json
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from passport.organizer import Decision, PageResult
from passport.schema import PatientProfile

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
CREATE TABLE IF NOT EXISTS patients (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    as_of TEXT,
    edits TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS readings (
    upload_id TEXT NOT NULL REFERENCES uploads (id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY (upload_id, page_number)
);
CREATE TABLE IF NOT EXISTS decisions (
    patient_id TEXT NOT NULL,
    issue_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    PRIMARY KEY (patient_id, issue_id)
);
CREATE TABLE IF NOT EXISTS texts (
    patient_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (patient_id, kind)
);
CREATE TABLE IF NOT EXISTS shares (
    secret_hash TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    who TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (day, who)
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
        db.execute("PRAGMA foreign_keys = ON")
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

    # --- What the Reader found -------------------------------------------

    def save_readings(self, patient_id: str, pages: list[PageResult]) -> None:
        """Keep each page's reading, so a paper is only ever paid for once."""
        with self._connect() as db:
            own = {r["id"] for r in db.execute("SELECT id FROM uploads WHERE patient_id = ?", (patient_id,))}
            db.executemany(
                "INSERT OR REPLACE INTO readings VALUES (?, ?, ?)",
                [(p.upload_id, p.page_number, p.model_dump_json()) for p in pages if p.upload_id in own],
            )

    def load_readings(self, patient_id: str) -> list[PageResult]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT result FROM readings JOIN uploads ON uploads.id = upload_id "
                "WHERE patient_id = ? ORDER BY uploads.created_at, uploads.rowid, page_number",
                (patient_id,),
            ).fetchall()
        return [PageResult.model_validate_json(row["result"]) for row in rows]

    # --- What the patient told us ------------------------------------------

    def ensure_patient(self, patient_id: str, as_of: date | None = None) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO patients (id, created_at, as_of) VALUES (?, ?, ?)",
                (patient_id, datetime.now(UTC).isoformat(), as_of and as_of.isoformat()),
            )

    def as_of(self, patient_id: str) -> date | None:
        """Sample patients stay on the day they were made, so their story never goes stale."""
        with self._connect() as db:
            row = db.execute("SELECT as_of FROM patients WHERE id = ?", (patient_id,)).fetchone()
        return date.fromisoformat(row["as_of"]) if row and row["as_of"] else None

    def save_edits(self, patient_id: str, edits: PatientProfile) -> None:
        self.ensure_patient(patient_id)
        with self._connect() as db:
            db.execute("UPDATE patients SET edits = ? WHERE id = ?", (edits.model_dump_json(), patient_id))

    def load_edits(self, patient_id: str) -> PatientProfile:
        with self._connect() as db:
            row = db.execute("SELECT edits FROM patients WHERE id = ?", (patient_id,)).fetchone()
        return PatientProfile.model_validate_json(row["edits"]) if row else PatientProfile()

    def save_decision(self, patient_id: str, issue_id: str, decision: Decision | None) -> None:
        """Remember the answer to one issue. None takes the answer back."""
        with self._connect() as db:
            if decision is None:
                db.execute("DELETE FROM decisions WHERE patient_id = ? AND issue_id = ?", (patient_id, issue_id))
            else:
                db.execute(
                    "INSERT OR REPLACE INTO decisions VALUES (?, ?, ?)",
                    (patient_id, issue_id, decision.model_dump_json()),
                )

    def load_decisions(self, patient_id: str) -> dict[str, Decision]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM decisions WHERE patient_id = ?", (patient_id,)).fetchall()
        return {row["issue_id"]: Decision.model_validate_json(row["decision"]) for row in rows}

    # --- Texts written by the AI ---------------------------------------------

    def save_text(self, patient_id: str, kind: str, fingerprint: str, content: dict) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO texts VALUES (?, ?, ?, ?)",
                (patient_id, kind, fingerprint, json.dumps(content)),
            )

    def load_text(self, patient_id: str, kind: str, fingerprint: str) -> dict | None:
        """The saved text, but only if the facts have not changed since it was written."""
        with self._connect() as db:
            row = db.execute(
                "SELECT content FROM texts WHERE patient_id = ? AND kind = ? AND fingerprint = ?",
                (patient_id, kind, fingerprint),
            ).fetchone()
        return json.loads(row["content"]) if row else None

    # --- Links for a doctor --------------------------------------------------

    @staticmethod
    def _hash(secret: str) -> str:
        return hashlib.sha256(secret.encode()).hexdigest()

    def create_share(self, patient_id: str, hours: int = 24) -> tuple[str, datetime]:
        """A new link replaces the old one. Only a fingerprint of the secret is stored."""
        secret = secrets.token_urlsafe(24)
        expires = datetime.now(UTC) + timedelta(hours=hours)
        with self._connect() as db:
            db.execute("DELETE FROM shares WHERE patient_id = ?", (patient_id,))
            db.execute("INSERT INTO shares VALUES (?, ?, ?)", (self._hash(secret), patient_id, expires.isoformat()))
        return secret, expires

    def open_share(self, secret: str) -> str | None:
        """The patient behind a link, or None if it is wrong, expired or switched off."""
        with self._connect() as db:
            row = db.execute("SELECT * FROM shares WHERE secret_hash = ?", (self._hash(secret),)).fetchone()
        if row is None or datetime.fromisoformat(row["expires_at"]) < datetime.now(UTC):
            return None
        return row["patient_id"]

    def delete_shares(self, patient_id: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM shares WHERE patient_id = ?", (patient_id,))

    # --- Daily limits and cleaning up ------------------------------------------

    def use(self, amount: int, limits: dict[str, int]) -> str | None:
        """Count AI use against every limit at once. Returns the limit that is full, if any."""
        day = datetime.now(UTC).date().isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for who, limit in limits.items():
                row = db.execute("SELECT count FROM usage WHERE day = ? AND who = ?", (day, who)).fetchone()
                if (row["count"] if row else 0) + amount > limit:
                    return who
            db.executemany(
                "INSERT INTO usage VALUES (?, ?, ?) ON CONFLICT (day, who) DO UPDATE SET count = count + excluded.count",
                [(day, who, amount) for who in limits],
            )
            db.execute("DELETE FROM usage WHERE day < ?", (day,))
        return None

    def erase_patient(self, patient_id: str) -> None:
        """Remove every trace of one patient, including the original files."""
        for upload in self.list_uploads(patient_id):
            self.delete_upload(patient_id, upload.id)
        with self._connect() as db:
            for table in ("decisions", "texts", "shares"):
                db.execute(f"DELETE FROM {table} WHERE patient_id = ?", (patient_id,))
            db.execute("DELETE FROM patients WHERE id = ?", (patient_id,))

    def erase_older_than(self, hours: int) -> int:
        oldest = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
        with self._connect() as db:
            rows = db.execute("SELECT id FROM patients WHERE created_at < ?", (oldest,)).fetchall()
        for row in rows:
            self.erase_patient(row["id"])
        return len(rows)
