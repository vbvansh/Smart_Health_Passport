"""Everything the website can do for one patient, in one place.

The website only passes requests on to this class. That keeps the rules about
limits, privacy and rebuilding the passport testable without a browser.
"""

import hashlib
import json
import logging
import os
import threading
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from passport.ai import AI, AIUnavailable, OpenAIClient
from passport.documents import Page, UnreadableFile, count_pages, load_page, sniff_media_type
from passport.organizer import Decision, PageResult, organize
from passport.schema import HealthPassport, PatientProfile
from passport.store import PassportStore, Upload
from passport.translator import (
    DoctorBrief,
    PlainSummary,
    build_brief,
    explain,
    facts_as_text,
    summarise_for_doctor,
)
from passport.workflow import build_workflow

log = logging.getLogger("passport")
SAMPLES = Path(__file__).parent.parent / "samples"
MAX_FILE_BYTES = 10_000_000
MAX_FILES = 40
MAX_NOTE_LETTERS = 8000


class NotAllowed(ValueError):
    """A request we refuse. The message is safe to show to people."""


class Job(BaseModel):
    """Progress of reading new papers."""

    state: str = "idle"  # idle, reading, done, failed
    done: int = 0
    total: int = 0
    message: str = ""


class PassportService:
    def __init__(self, store: PassportStore, ai: AI | None = None) -> None:
        self.store = store
        self._ai = ai
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.pages_per_day = int(os.environ.get("PAGES_PER_DAY", 120))
        self.pages_per_visitor = int(os.environ.get("PAGES_PER_VISITOR", 25))
        self.disk_limit = int(os.environ.get("DISK_LIMIT_MB", 400)) * 1_000_000

    @property
    def ai(self) -> AI:
        if self._ai is None:
            self._ai = OpenAIClient()
        return self._ai

    def _use_ai(self, patient_id: str, amount: int) -> None:
        full = self.store.use(amount, {"everyone": self.pages_per_day, patient_id: self.pages_per_visitor})
        if full == "everyone":
            raise NotAllowed("This demo has reached its daily AI limit. The sample patients still work.")
        if full:
            raise NotAllowed(f"You can read {self.pages_per_visitor} pages a day in this demo.")

    # --- Papers -------------------------------------------------------------

    def add_file(self, patient_id: str, file_name: str, content: bytes) -> Upload:
        if self.store.as_of(patient_id):
            raise NotAllowed("This is a sample patient. Start your own passport to add papers.")
        if len(content) > MAX_FILE_BYTES:
            raise NotAllowed("This file is too large. The limit is 10 MB.")
        if len(self.store.list_uploads(patient_id)) >= MAX_FILES:
            raise NotAllowed(f"You can add up to {MAX_FILES} papers in this demo.")
        if sum(f.stat().st_size for f in self.store.uploads_folder.iterdir()) > self.disk_limit:
            raise NotAllowed("The demo's storage is full right now. Please try again later.")
        media_type = sniff_media_type(content)
        if media_type is None:
            raise NotAllowed("Please use a photo (JPG, PNG, WEBP), a PDF, a text file or a voice note.")
        self.store.ensure_patient(patient_id)
        return self.store.save_upload(patient_id, file_name[:120], media_type, content)

    def add_note(self, patient_id: str, text: str) -> Upload:
        text = text.strip()
        if not text:
            raise NotAllowed("The note is empty.")
        if len(text) > MAX_NOTE_LETTERS:
            raise NotAllowed(f"Please keep notes under {MAX_NOTE_LETTERS} letters.")
        return self.add_file(patient_id, "My note.txt", text.encode())

    def remove_file(self, patient_id: str, upload_id: str) -> None:
        self.store.delete_upload(patient_id, upload_id)

    def open_page(self, patient_id: str, upload: Upload, number: int) -> Page:
        path = self.store.upload_path(upload)
        if not upload.media_type.startswith("audio/"):
            return load_page(path, upload.media_type, number)
        saved = self.store.load_text(patient_id, f"voice-{upload.id}", upload.id)
        if saved is None:
            saved = {"text": self.ai.transcribe(path)}
            self.store.save_text(patient_id, f"voice-{upload.id}", upload.id, saved)
        return Page(1, text=saved["text"])

    # --- Reading new papers in the background ---------------------------------

    def job(self, patient_id: str) -> Job:
        return self._jobs.get(patient_id, Job())

    def start_reading(self, patient_id: str, wait: bool = False) -> Job:
        """Read every paper that has not been read yet."""
        with self._lock:
            if self.job(patient_id).state == "reading":
                return self.job(patient_id)
            read = {p.upload_id for p in self.store.load_readings(patient_id) if p.reading}
            jobs, unreadable = [], []
            for upload in self.store.list_uploads(patient_id):
                if upload.id in read:
                    continue
                try:
                    count = count_pages(self.store.upload_path(upload), upload.media_type)
                except UnreadableFile as error:
                    unreadable.append(PageResult(upload_id=upload.id, file_name=upload.file_name, error=str(error)))
                    continue
                for number in range(1, count + 1):
                    jobs.append(
                        dict(
                            upload_id=upload.id, file_name=upload.file_name, number=number, count=count,
                            open_page=lambda u=upload, n=number: self.open_page(patient_id, u, n),
                        )
                    )  # fmt: skip
            self.store.save_readings(patient_id, unreadable)
            if jobs:
                self._use_ai(patient_id, len(jobs))
            self._jobs[patient_id] = Job(state="reading" if jobs else "done", total=len(jobs))
        if jobs:
            worker = threading.Thread(target=self._read, args=(patient_id, jobs), daemon=True)
            worker.start()
            if wait:
                worker.join()
        return self.job(patient_id)

    def _read(self, patient_id: str, jobs: list[dict]) -> None:
        job = self._jobs[patient_id]
        try:
            steps = build_workflow(self.ai).stream(
                {"patient_id": patient_id, "jobs": jobs}, {"max_concurrency": 5}, stream_mode="updates"
            )
            for step in steps:
                if "read" in step:
                    self.store.save_readings(patient_id, step["read"]["results"])
                    job.done += 1
            job.state = "done"
        except AIUnavailable as error:
            job.state, job.message = "failed", str(error)
        except Exception:
            log.exception("Reading failed")  # Never logs the patient's facts, only where it broke.
            job.state, job.message = "failed", "Something went wrong while reading. Please try again."

    # --- The passport -----------------------------------------------------------

    def today(self, patient_id: str) -> date:
        return self.store.as_of(patient_id) or date.today()

    def passport(self, patient_id: str) -> HealthPassport:
        return organize(
            patient_id,
            self.store.load_readings(patient_id),
            self.store.load_decisions(patient_id),
            self.store.load_edits(patient_id),
            self.today(patient_id),
        )

    def decide(self, patient_id: str, issue_id: str, decision: Decision | None) -> HealthPassport:
        if decision is not None and issue_id not in {i.id for i in self.passport(patient_id).flagged_issues}:
            raise NotAllowed("This point no longer exists.")
        self.store.save_decision(patient_id, issue_id, decision)
        return self.passport(patient_id)

    def edit_profile(self, patient_id: str, edits: PatientProfile) -> HealthPassport:
        self.store.save_edits(patient_id, edits)
        return self.passport(patient_id)

    # --- Words for the patient and the doctor -------------------------------------

    def _fingerprint(self, passport: HealthPassport, today: date) -> str:
        return hashlib.sha256(facts_as_text(passport, today).encode()).hexdigest()

    def explanation(self, patient_id: str, language: str = "en") -> PlainSummary:
        passport, today = self.passport(patient_id), self.today(patient_id)
        fingerprint = self._fingerprint(passport, today)
        if saved := self.store.load_text(patient_id, f"explain-{language}", fingerprint):
            return PlainSummary(**saved)
        self._use_ai(patient_id, 1)
        text = explain(self.ai, passport, language, today)
        self.store.save_text(patient_id, f"explain-{language}", fingerprint, text.model_dump())
        return text

    def brief(self, patient_id: str) -> DoctorBrief:
        passport, today = self.passport(patient_id), self.today(patient_id)
        fingerprint = self._fingerprint(passport, today)
        saved = self.store.load_text(patient_id, "summary", fingerprint)
        if saved is None:
            self._use_ai(patient_id, 1)
            saved = {"summary": summarise_for_doctor(self.ai, passport, today)}
            self.store.save_text(patient_id, "summary", fingerprint, saved)
        return build_brief(passport, saved["summary"], today)

    # --- Sample patients and starting over ------------------------------------------

    def load_sample(self, patient_id: str, name: str) -> HealthPassport:
        """Fill this visitor's passport with a sample patient the agents already read."""
        folder = SAMPLES / name
        if name not in {"meera", "daniel"}:
            raise NotAllowed("There is no such sample patient.")
        prepared = json.loads((folder / "prepared.json").read_text("utf-8"))
        self.erase(patient_id)
        today = date.fromisoformat(prepared["today"])
        self.store.ensure_patient(patient_id, as_of=today)
        pages = [PageResult(**page) for page in prepared["pages"]]
        new_ids = {}
        for file_name in dict.fromkeys(p.upload_id for p in pages):
            content = (folder / file_name).read_bytes()
            new_ids[file_name] = self.store.save_upload(patient_id, file_name, sniff_media_type(content), content).id
        for page in pages:
            page.upload_id = new_ids[page.upload_id]
        self.store.save_readings(patient_id, pages)

        passport = self.passport(patient_id)
        fingerprint = self._fingerprint(passport, today)
        self.store.save_text(patient_id, "summary", fingerprint, {"summary": prepared["summary"]})
        for language, text in prepared["explanations"].items():
            self.store.save_text(patient_id, f"explain-{language}", fingerprint, text)
        return passport

    def erase(self, patient_id: str) -> None:
        self.store.erase_patient(patient_id)
        self._jobs.pop(patient_id, None)
