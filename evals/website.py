"""Fills both clinic forms and prints the doctor's page for all 118 Synthea patients.

This runs the real website in a real browser. Forms are filled by the robot in
passport/autofill.py, then read back from the page and compared with the truth.

    uv run python -m evals.website
"""

import hashlib
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import pypdfium2 as pdfium
import uvicorn
from playwright.sync_api import sync_playwright

from evals.common import save_result
from evals.organizer import TODAY, papers_of
from evals.synthea import Patient, load_patients
from passport.autofill import fill_page_by_page
from passport.schema import PatientProfile
from passport.translator import BriefSummary, current_medicines

READ_BACK = """() => Object.fromEntries([...document.querySelectorAll('input, select, textarea')].map((b) => [
  b.type === 'radio' ? `${b.name}:${b.closest('label').textContent.trim()}` : b.id || b.name,
  ['radio', 'checkbox'].includes(b.type) ? b.checked : b.tagName === 'SELECT' ? b.options[b.selectedIndex].textContent.trim() : b.value]))"""


class LongSummary:
    """Stands in for the AI, with the longest summary it is allowed to write."""

    def fill(self, form, *_args, **_options):
        return BriefSummary(summary=("Adult with several long-term conditions and recent changes in treatment " * 9)[:650].strip() + ".")


def expected(patient: Patient, passport, clinic: str) -> tuple[dict, list[str], list[str]]:
    """Exact answers, boxes that must contain every listed item, and boxes that must stay empty."""
    names = patient.name.split()
    substances = [a["substance"] for a in patient.allergies]
    if clinic == "riverside":
        exact = {
            "fn": names[0], "ln": names[-1], "dob": patient.birth.isoformat(), "ad": patient.address, "ph": "555-0100",
            "sex:Male": patient.sex == "male", "sex:Female": patient.sex == "female", "sex:Other": False,
            "ec": "Pat Example", "er": "sibling", "ep": "555-0199", "al:Yes": bool(substances), "al:No": False, "td": TODAY.isoformat(),
        }  # fmt: skip
        return exact, ["ald", "md"], ["ssn", "rv", "sg", "ag", "em", "ic", "mid"]
    age = TODAY.year - patient.birth.year - ((TODAY.month, TODAY.day) < (patient.birth.month, patient.birth.day))
    exact = {
        "pname": patient.name, "age": str(age), "gender": patient.sex.capitalize(), "mob": "555-0100", "addr": patient.address,
        "ename": "Pat Example", "erel": "sibling", "emob": "555-0199", "bg": "Select", "date": TODAY.isoformat(),
    }  # fmt: skip
    return exact, ["allergy", "meds"], ["aad", "cc", "sign"]


def check(patients: list[Patient]) -> list[dict]:
    """Runs in its own process: its own website, its own browser."""
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["DATA_FOLDER"] = folder.name
    from passport import web

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(web.app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    service = web.app.state.service
    service._ai = LongSummary()
    service.pages_per_day = 10_000
    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for patient in patients:
            token = secrets.token_urlsafe(32)
            me = hashlib.sha256(token.encode()).hexdigest()[:32]
            service.store.ensure_patient(me, as_of=TODAY)
            pages = papers_of(patient)
            for number, paper in enumerate(pages):
                paper.upload_id = service.store.save_upload(me, paper.file_name, "text/plain", str(number).encode()).id
            service.store.save_readings(me, pages)
            service.store.save_edits(me, PatientProfile(address=patient.address, phone="555-0100",
                                                        emergency_contact="Pat Example (sibling)", emergency_phone="555-0199"))
            passport = service.passport(me)
            context = browser.new_context(locale="en-GB")
            context.add_cookies([{"name": "visitor", "value": token, "url": f"http://127.0.0.1:{port}"}])
            page = context.new_page()
            problems: list[str] = []
            page.on("pageerror", lambda error, found=problems: found.append(f"page error: {error}"))
            checks = 0
            for clinic in ("sunrise", "riverside"):
                page.goto(f"http://127.0.0.1:{port}/clinics/{clinic}.html")
                fill_page_by_page(page, passport, TODAY)
                seen = page.evaluate(READ_BACK)
                exact, lists, empty = expected(patient, passport, clinic)
                for box, value in exact.items():
                    checks += 1
                    if seen[box] != value:
                        problems.append(f"{clinic} {box}: expected {value!r}, found {seen[box]!r}")
                for box in empty:
                    checks += 1
                    if seen[box]:
                        problems.append(f"{clinic} {box} should be empty but has {seen[box]!r}")
                wanted = {lists[0]: [a["substance"] for a in patient.allergies], lists[1]: [m.name for m in current_medicines(passport, TODAY)]}
                for box, items in wanted.items():
                    for item in items:
                        checks += 1
                        if item not in seen[box]:
                            problems.append(f"{clinic} {box} is missing {item!r}")
                checks += 1
                if page.locator(".sent").count():
                    problems.append(f"{clinic}: the form was submitted")
            page.goto(f"http://127.0.0.1:{port}/#doctor")
            page.wait_for_selector(".brief")
            with pdfium.PdfDocument(page.pdf(prefer_css_page_size=True)) as document:
                brief_pages = len(document)
            context.close()
            service.erase(me)
            results.append({"patient": patient.name, "checks": checks, "problems": problems, "brief_pages": brief_pages})
        browser.close()
    server.should_exit = True
    return results


def main() -> None:
    started = time.time()
    patients = sorted(load_patients(), key=lambda p: -sum(len(v.results) for v in p.visits))
    workers = max(1, min(8, (os.cpu_count() or 2) - 4))
    with ProcessPoolExecutor(workers) as pool:
        done = [r for part in pool.map(check, [patients[i::workers] for i in range(workers)]) for r in part]
    problems = [p for r in done for p in r["problems"]]
    result = {
        "patients": len(done),
        "forms_filled": 2 * len(done),
        "boxes_checked": sum(r["checks"] for r in done),
        "boxes_wrong": len(problems),
        "briefs_that_fit_one_page": sum(r["brief_pages"] == 1 for r in done),
        "seconds": round(time.time() - started),
    }
    print(json.dumps(result, indent=1))
    print(*Counter(problems).most_common(12), sep="\n")
    print("Longer than a page:", [(r["patient"], r["brief_pages"]) for r in done if r["brief_pages"] != 1][:10])
    save_result("website", result)


if __name__ == "__main__":
    main()
