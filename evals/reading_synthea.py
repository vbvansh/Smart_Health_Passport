"""Reads one drawn paper for each of the 118 Synthea patients and compares it with the truth.

Unlike the EkaCare test, no second AI is involved in the marking: we drew the
papers ourselves, so plain code can compare every field exactly.

    uv run python -m evals.reading_synthea
"""

import json
import random
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from evals.common import DATA, paid_client, save_result
from evals.papers import Studio, lab_report, letter, prescription
from evals.synthea import Patient, load_patients
from passport.documents import load_page, sniff_media_type
from passport.medicines import clean_name, ingredients_of, same_strength, strength_of, times_a_day
from passport.organizer import is_same_person
from passport.reader import squash
from passport.workflow import build_page_loop

HOW_OFTEN = ["1-0-1", "1-0-0", "0-0-1", "twice daily", "once daily", "TDS", "three times a day", "SOS", "at bedtime", "once a week"]


def make_truth(number: int, patient: Patient) -> dict:
    """Choose what goes on this patient's paper: a prescription, a lab report or a visit letter."""
    rng = random.Random(number)
    by_results = [v for v in patient.visits if len(v.results) >= 3]
    by_medicines = [v for v in patient.visits if v.medicines]
    kind = ["prescription", "lab_report", "letter"][number % 3]
    if kind == "lab_report" and not by_results:
        kind = "prescription"
    if kind != "lab_report" and not by_medicines:
        kind = "lab_report" if by_results else "letter"
    visit = (by_results if kind == "lab_report" else by_medicines or patient.visits)[-1]
    medicines = [] if kind == "lab_report" else [
        {"name": m["name"].split(" [")[0], "frequency": rng.choice(HOW_OFTEN)}
        for v in reversed(by_medicines) for m in v.medicines
    ][:6]  # fmt: skip
    return {
        "number": number, "kind": kind, "name": patient.name, "birth": patient.birth.isoformat(),
        "date": visit.day.isoformat(), "handwritten": kind == "prescription" and number % 2 == 0,
        "medicines": medicines,
        "results": visit.results[:22] if kind == "lab_report" else [],
        "conditions": visit.conditions[:5] if kind == "letter" else [],
        "allergies": [a["substance"] for a in patient.allergies][:6] if kind == "letter" else [],
    }  # fmt: skip


def draw(truths: list[dict]) -> list[bytes]:
    papers = []
    with Studio() as studio:
        for t in truths:
            style = t["number"]
            who = {"Patient": t["name"], "Date of birth": t["birth"]}
            if t["kind"] == "lab_report":
                html = lab_report({"facility": "Harbor Laboratory", "who": who | {"Collected": t["date"]}, "results": [
                    {"name": r["name"], "value": r["value"], "unit": r["unit"]} for r in t["results"]]}, style)
                papers.append(studio.photo(html, style))
            elif t["kind"] == "prescription":
                html = prescription({"facility": "Harbor Clinic", "doctor": "Dr. Ellen Moss", "date": t["date"], "who": who,
                                     "medicines": t["medicines"]}, style, t["handwritten"])
                papers.append(studio.photo(html, style))
            else:
                papers.append(studio.pdf(letter({
                    "facility": "Harbor Clinic", "title": "Visit summary", "doctor": "Dr. Ellen Moss", "who": who | {"Visit date": t["date"]},
                    "sections": {
                        "Diagnoses": t["conditions"] or "None recorded",
                        "Allergies": ", ".join(t["allergies"]) or "No known allergies",
                        "Medications": [f"{m['name']}, {m['frequency']}" for m in t["medicines"]] or "None"}}, style)))
    return papers  # fmt: skip


def compare(t: dict, reading) -> dict[str, tuple[int, int, int]]:
    """Per field: how many are right, how many were on the paper, how many were read."""

    def match(expected: list, found: list, same) -> tuple[int, int, int]:
        left, right = list(found), 0
        for item in expected:
            hit = next((f for f in left if same(item, f)), None)
            if hit is not None:
                left.remove(hit)
                right += 1
        return right, len(expected), len(found)

    same_name = lambda e, f: (  # noqa: E731
        squash(clean_name(e["name"])) == squash(clean_name(f.name)) or ingredients_of(e["name"]) == ingredients_of(f.name, f.generic_name)
    )
    same_dose = lambda e, f: same_name(e, f) and same_strength(  # noqa: E731
        strength_of(e["name"]), strength_of(f.name, f.dose, f.generic_name)) and (strength_of(e["name"]) is None or strength_of(f.name, f.dose, f.generic_name) is not None)
    same_often = lambda e, f: same_name(e, f) and times_a_day(e["frequency"]) == times_a_day(f.frequency or f.timing)  # noqa: E731
    same_result = lambda e, f: squash(e["name"]) == squash(f.test_name) and e["value"] == f.value.strip()  # noqa: E731
    same_text = lambda e, f: squash(e) == squash(f)  # noqa: E731
    return {
        "patient name": (int(bool(reading.patient_name) and is_same_person(t["name"], reading.patient_name or "-")), 1, int(bool(reading.patient_name))),
        "date of birth": (int(reading.patient_date_of_birth == t["birth"]), 1, int(bool(reading.patient_date_of_birth))),
        "paper date": (int(reading.document_date == t["date"]), 1, int(bool(reading.document_date))),
        "medicine name": match(t["medicines"], reading.medications, same_name),
        "medicine strength": match(t["medicines"], reading.medications, same_dose),
        "how often": match(t["medicines"], reading.medications, same_often),
        "lab result": match(t["results"], reading.lab_results, same_result),
        "lab unit": match(t["results"], reading.lab_results, lambda e, f: same_result(e, f) and squash(e["unit"]) == squash(f.unit or "")),
        "condition": match(t["conditions"], [c.name for c in reading.conditions], same_text),
        "allergy": match(t["allergies"], [a.substance for a in reading.allergies], same_text),
    }  # fmt: skip


def main() -> None:
    started = time.time()
    truths = [make_truth(n, p) for n, p in enumerate(load_patients())]
    with ProcessPoolExecutor(4) as pool:
        parts = list(pool.map(draw, [truths[i::4] for i in range(4)]))
    papers = {t["number"]: paper for i in range(4) for t, paper in zip(truths[i::4], parts[i], strict=True)}
    print(f"Drew {len(papers)} papers in {time.time() - started:.0f}s")

    with tempfile.TemporaryDirectory() as folder, paid_client("synthea reading") as ai:
        loop = build_page_loop(ai)

        def read(t: dict) -> dict:
            path = Path(folder) / str(t["number"])
            path.write_bytes(papers[t["number"]])
            kind = sniff_media_type(papers[t["number"]])
            job = dict(upload_id="x", file_name="x", number=1, count=1, open_page=lambda: load_page(path, kind))
            result = loop.invoke({"job": job})["results"][0]
            scores = compare(t, result.reading) if result.reading else None
            return {"truth": t, "looks": result.looks, "error": result.error, "scores": scores,
                    "reading": result.reading and result.reading.model_dump()}  # fmt: skip

        with ThreadPoolExecutor(24) as pool:
            done = list(pool.map(read, truths))

    (DATA / "synthea-reading-details.json").write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for d in done:
        for name, counts in (d["scores"] or {}).items():
            totals[name] = [a + b for a, b in zip(totals[name], counts, strict=True)]
    result = {
        "papers": len(done),
        "kinds": {k: sum(d["truth"]["kind"] == k for d in done) for k in ("prescription", "lab_report", "letter")},
        "handwritten_style": sum(d["truth"]["handwritten"] for d in done),
        "could_not_read": sum(d["scores"] is None for d in done),
        "second_looks": sum(d["looks"] > 1 for d in done),
        "fields": {
            name: {"on_the_paper": there, "found": round(right / there, 3) if there else None,
                   "invented_or_wrong": round(1 - right / read_, 3) if read_ else None}
            for name, (right, there, read_) in totals.items()
        },
        "dollars": round(ai.spent, 3),
        "seconds": round(time.time() - started),
    }  # fmt: skip
    print(json.dumps(result, indent=1))
    save_result("reading_synthea", result)


if __name__ == "__main__":
    main()
