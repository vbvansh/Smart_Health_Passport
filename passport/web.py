"""The website: a thin layer that turns browser requests into service calls.

    uv run uvicorn passport.web:app --reload
"""

import hashlib
import os
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import anyio
import segno
from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from passport.ai import AIUnavailable
from passport.documents import UnreadableFile
from passport.forms import FormField, fill_form
from passport.organizer import Decision
from passport.schema import HealthPassport, PatientProfile
from passport.service import MAX_FILE_BYTES, NotAllowed, PassportService
from passport.store import PassportStore, UnknownUpload
from passport.translator import LANGUAGES, current_medicines

STATIC = Path(__file__).parent / "static"
KEEP_HOURS = 24
ON_HTTPS = bool(os.environ.get("RENDER"))  # Render sets this by itself.


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.service = PassportService(PassportStore(os.environ.get("DATA_FOLDER", "data/website")))

    async def clean_up() -> None:
        while True:
            await anyio.to_thread.run_sync(app.state.service.store.erase_older_than, KEEP_HOURS)
            await anyio.sleep(1800)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(clean_up)
        yield
        tasks.cancel_scope.cancel()


app = FastAPI(title="Smart Health Passport", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# --- Safety around every request ------------------------------------------------

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "SAMEORIGIN",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
}
_recent: dict[str, deque[float]] = defaultdict(deque)


def _too_many(request: Request, limit: int = 90) -> bool:
    """At most `limit` changing requests per minute from one address."""
    # Anyone can invent an "x-forwarded-for" address. This one is set by Cloudflare, in front of Render.
    confirmed = request.headers.get("cf-connecting-ip", "") if ON_HTTPS else ""
    address = confirmed or (request.client.host if request.client else "?")
    now, times = time.monotonic(), _recent[address]
    while times and now - times[0] > 60:
        times.popleft()
    times.append(now)
    if len(_recent) > 5000:
        _recent.clear()
    return len(times) > limit


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method not in ("GET", "HEAD"):
        # Another website must not be able to press buttons in a visitor's passport.
        origin = request.headers.get("origin")
        if origin and re.sub(r"^https?://", "", origin) != request.headers.get("host"):
            return JSONResponse({"detail": "This request came from another website."}, 403)
        if int(request.headers.get("content-length") or 0) > MAX_FILE_BYTES + 100_000:
            return JSONResponse({"detail": "This file is too large. The limit is 10 MB."}, 413)
        if _too_many(request):
            return JSONResponse({"detail": "Too many requests. Please wait a minute."}, 429)
    response = await call_next(request)
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    if ON_HTTPS:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(NotAllowed)
@app.exception_handler(UnreadableFile)
async def refused(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 400)


@app.exception_handler(UnknownUpload)
async def not_found(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse({"detail": "This paper does not exist."}, 404)


@app.exception_handler(AIUnavailable)
async def ai_off(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 503)


# --- Who is asking --------------------------------------------------------------


def get_service(request: Request) -> PassportService:
    return request.app.state.service


def get_patient(response: Response, visitor: Annotated[str | None, Cookie()] = None) -> str:
    """Every browser gets its own passport, tied to a random secret in a cookie."""
    if not visitor or not re.fullmatch(r"[\w-]{43}", visitor):
        visitor = secrets.token_urlsafe(32)
        response.set_cookie(
            "visitor", visitor, max_age=KEEP_HOURS * 3600, httponly=True, samesite="lax", secure=ON_HTTPS
        )
    return hashlib.sha256(visitor.encode()).hexdigest()[:32]


Service = Annotated[PassportService, Depends(get_service)]
Patient = Annotated[str, Depends(get_patient)]


# --- What the page can ask for -----------------------------------------------------


class Overview(BaseModel):
    """Everything the page needs to draw itself."""

    passport: HealthPassport
    current_medicine_ids: list[str]
    unread: list[dict]
    is_sample: bool
    typed: PatientProfile


def overview(service: PassportService, patient: str) -> Overview:
    passport = service.passport(patient)
    read = {d.upload_id for d in passport.documents}
    return Overview(
        passport=passport,
        current_medicine_ids=[m.id for m in current_medicines(passport, service.today(patient))],
        unread=[{"id": u.id, "file_name": u.file_name} for u in service.store.list_uploads(patient) if u.id not in read],
        is_sample=service.store.as_of(patient) is not None,
        typed=service.store.load_edits(patient),
    )


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/passport")
def read_passport(service: Service, patient: Patient) -> Overview:
    return overview(service, patient)


@app.delete("/api/passport")
def erase_passport(service: Service, patient: Patient) -> dict:
    service.erase(patient)
    return {"ok": True}


@app.post("/api/samples/{name}")
def load_sample(name: str, service: Service, patient: Patient) -> Overview:
    service.load_sample(patient, name)
    return overview(service, patient)


@app.post("/api/papers")
def add_paper(service: Service, patient: Patient, file: Annotated[UploadFile, File()]) -> dict:
    upload = service.add_file(patient, file.filename or "upload", file.file.read(MAX_FILE_BYTES + 1))
    return {"id": upload.id, "file_name": upload.file_name}


class Note(BaseModel):
    text: str = Field(max_length=20_000)


@app.post("/api/notes")
def add_note(note: Note, service: Service, patient: Patient) -> dict:
    upload = service.add_note(patient, note.text)
    return {"id": upload.id, "file_name": upload.file_name}


@app.delete("/api/papers/{upload_id}")
def remove_paper(upload_id: str, service: Service, patient: Patient) -> Overview:
    service.remove_file(patient, upload_id)
    return overview(service, patient)


@app.get("/api/papers/{upload_id}/pages/{number}")
def show_page(upload_id: str, number: int, service: Service, patient: Patient) -> Response:
    """The original page: a picture when there is one, otherwise its text."""
    page = service.open_page(patient, service.store.get_upload(patient, upload_id), number)
    if page.image:
        return Response(page.image, media_type="image/jpeg")
    return Response(page.text or "", media_type="text/plain; charset=utf-8")


@app.post("/api/read")
def start_reading(service: Service, patient: Patient):
    return service.start_reading(patient)


@app.get("/api/read")
def reading_progress(service: Service, patient: Patient):
    return service.job(patient)


class DecisionIn(BaseModel):
    note: str = Field("", max_length=500)
    keep: str | None = Field(None, max_length=60)


@app.put("/api/issues/{issue_id}")
def settle_issue(issue_id: str, decision: DecisionIn, service: Service, patient: Patient) -> Overview:
    service.decide(patient, issue_id, Decision(**decision.model_dump()))
    return overview(service, patient)


@app.delete("/api/issues/{issue_id}")
def reopen_issue(issue_id: str, service: Service, patient: Patient) -> Overview:
    service.decide(patient, issue_id, None)
    return overview(service, patient)


@app.put("/api/profile")
def edit_profile(profile: PatientProfile, service: Service, patient: Patient) -> Overview:
    if any(isinstance(v, str) and len(v) > 300 for v in profile.model_dump().values()):
        raise NotAllowed("Please keep each answer under 300 letters.")
    service.edit_profile(patient, profile)
    return overview(service, patient)


@app.get("/api/languages")
def languages() -> dict[str, str]:
    return LANGUAGES


@app.get("/api/explanation/{language}")
def explanation(language: str, service: Service, patient: Patient):
    if language not in LANGUAGES:
        raise NotAllowed("This language is not available yet.")
    return service.explanation(patient, language)


def full_brief(service: PassportService, patient: str) -> dict:
    p = service.passport(patient).profile
    who = p.model_dump(mode="json", include={"full_name", "date_of_birth", "sex", "blood_group", "emergency_contact", "emergency_phone"})
    return {"who": who, "made_on": service.today(patient).isoformat(), "brief": service.brief(patient)}


@app.get("/api/brief")
def doctor_brief(service: Service, patient: Patient):
    return full_brief(service, patient)


@app.post("/api/share")
def share(request: Request, service: Service, patient: Patient) -> dict:
    if not service.passport(patient).documents:
        raise NotAllowed("Add a paper first, so there is something to share.")
    secret, expires = service.store.create_share(patient, KEEP_HOURS)
    # The secret sits after '#', which browsers never send to servers or put in logs.
    link = f"{'https' if ON_HTTPS else request.url.scheme}://{request.headers['host']}/shared.html#{secret}"
    code = segno.make(link, error="m").svg_data_uri(scale=5, border=2, dark="#10231f", light="#ffffff")
    return {"link": link, "expires_at": expires, "qr": code}


@app.delete("/api/share")
def stop_sharing(service: Service, patient: Patient) -> dict:
    service.store.delete_shares(patient)
    return {"ok": True}


class ShareSecret(BaseModel):
    secret: str = Field(max_length=100)


@app.post("/api/shared")
def open_shared(body: ShareSecret, service: Service):
    """Only the one-page brief is shared, never the papers or the full passport."""
    patient = service.store.open_share(body.secret)
    if patient is None:
        raise HTTPException(404, "This link has expired or was switched off.")
    return full_brief(service, patient)


class FormIn(BaseModel):
    fields: list[FormField] = Field(max_length=120)


@app.post("/api/form-answers")
def form_answers(form: FormIn, service: Service, patient: Patient):
    return fill_form(form.fields, service.passport(patient), service.today(patient))


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
