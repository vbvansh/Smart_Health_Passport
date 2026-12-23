"""How well does the Reader read real Indian prescriptions and lab reports?

Uses the EkaCare set: 288 real, anonymised images with checklists written from
answers labelled by doctors. Our form is translated into the layout those
checklists expect, then a second AI ticks each line yes or no.

    uv run python -m evals.ekacare                 a small sample
    uv run python -m evals.ekacare --all           all 288 images
"""

import argparse
import io
import json
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import pyarrow.parquet as pq
from PIL import Image
from pydantic import BaseModel

from evals.common import DATA, paid_client, save_result
from passport.documents import Page, _to_jpeg
from passport.reader import PageReading, squash
from passport.workflow import build_page_loop

FOLDER = DATA / "ekacare"
# Checklist lines about layout, or about details a health passport does not keep.
NOT_KEPT = {"required_field", "array_format", "specimen_source", "test_method", "context_type"}


class Tick(BaseModel):
    line: int
    met: bool


class Ticks(BaseModel):
    ticks: list[Tick]


JUDGE = """You mark an extraction against a checklist. For every numbered line decide whether the extraction meets it.
Judge the meaning, not the layout: accept different capitals, spacing, abbreviations and field order.
An empty value, null and 'None' all mean the same. The same information may sit in a different field of the same
medicine or test; that still counts. So if a line expects None but a value was given, it is met only when the
checklist itself puts that same information in another field of that medicine. Otherwise the value was made up: not met.
For dates, the same day is enough; ignore the time of day.
Wrong numbers, wrong units and wrong medicines are never met. Return every line number exactly once."""


def as_ekacare(reading: PageReading, kind: str) -> dict:
    """Our form, rearranged into the layout the checklists describe."""
    if kind == "Lab-report":
        tests: dict[tuple, dict] = {}
        for r in reading.lab_results:
            test = tests.setdefault(
                (r.test_name, r.panel, r.unit, r.reference_range),
                {"test_name": r.test_name, "values": [], "range": r.reference_range, "unit": r.unit,
                 "panel_name": r.panel, "specimen": {"value": r.specimen}},
            )  # fmt: skip
            test["values"].append({"value": r.value, "context": {"name": r.test_date or reading.document_date}})
        return {"lab_report_elements": {"tests": list(tests.values())}}

    def dosage(m) -> str | None:
        # The checklists leave this empty when the strength is already part of the name.
        return None if m.dose and squash(m.dose) in squash(m.name) else m.dose

    def duration(m) -> str | None:
        return m.duration or (f"{m.start_date} to {m.end_date}" if m.start_date and m.end_date else None)

    by_kind = defaultdict(list)
    for c in reading.conditions:
        by_kind[c.kind].append(c.name)
    return {
        "prescription_elements": {
            "drug": [
                {"name": m.name, "generic": m.generic_name if m.generic_is_printed else None,
                 "frequency": m.frequency, "dosage": dosage(m), "medication_time": m.timing,
                 "duration": duration(m), "remarks": m.instructions}
                for m in reading.medications
            ],
            "symptoms": by_kind["symptom"],
            "diagnosis": by_kind["diagnosis"],
            "medical_history": by_kind["history"],
            "vitals": [{"name": r.test_name, "value": r.value, "unit": r.unit} for r in reading.lab_results],
            "labtests": reading.ordered_tests,
            "advice": reading.advice,
        }
    }  # fmt: skip


def checklist(text: str) -> list[tuple[int, str, str]]:
    found = re.findall(r"Rubric ID: (\d+)\s*\nCategory ID: (\S+)\s*\nCriterion: (.*?)(?=\n\s*\nRubric ID|\Z)", text, re.S)
    lines = [(int(n), category, line.strip()) for n, category, line in found]
    # Blank rows of a printed form: there is no result to read.
    blank = {m[1] for _, _, line in lines if (m := re.match(r"(.*) test contains the correct value 'None'", line, re.S))}
    # The annotators worked out the sample type themselves. Our Reader is told never to do that.
    guessed = {m[1] for _, _, line in lines if (m := re.match(r"Specimen source of (.*) test matches 'inferred'", line, re.S))}
    return [
        (n, category, line)
        for n, category, line in lines
        if category not in NOT_KEPT
        and not (category == "specimen_value" and any(f" {t} test " in line for t in guessed))
        and not any(f" {t} test " in f" {line}" or f"A test matching '{t}'" in line for t in blank)
    ]


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--all", action="store_true")
    options.add_argument("--step", type=int, default=24, help="use every Nth image")
    options.add_argument("--first", type=int, default=0, help="number of the first image")
    options.add_argument("--judge", default="gpt-6.1-terra")
    options.add_argument("--save", default="ekacare")
    options.add_argument("--workers", type=int, default=16)
    args = options.parse_args()

    rows = [row for path in sorted(FOLDER.glob("*.parquet")) for row in pq.read_table(path).to_pylist()]
    if not rows:
        raise SystemExit(f"No images in {FOLDER}. Run: uv run python -m evals.download")
    chosen = list(range(len(rows))) if args.all else list(range(args.first, len(rows), args.step))
    started = time.time()

    with paid_client("ekacare reading") as reader, paid_client("ekacare marking", args.judge) as judge:
        loop = build_page_loop(reader)

        def run(index: int) -> dict:
            row = rows[index]
            with Image.open(io.BytesIO(row["image"])) as picture:
                page = Page(1, _to_jpeg(picture))
            job = dict(upload_id=str(index), file_name=str(index), number=1, count=1, open_page=lambda: page)
            result = loop.invoke({"job": job})["results"][0]
            lines = checklist(row["rubrics"])
            done = {"index": index, "kind": row["document_type"], "looks": result.looks, "error": result.error}
            if result.reading is None:
                return done | {"marks": [(category, False) for _, category, _ in lines]}
            answer = json.dumps(as_ekacare(result.reading, row["document_type"]), ensure_ascii=False)
            marks: dict[int, bool] = {}
            for start in range(0, len(lines), 120):
                part = "\n".join(f"{n}. {line}" for n, _, line in lines[start : start + 120])
                ticks = judge.fill(Ticks, JUDGE, f"CHECKLIST\n{part}\n\nEXTRACTION\n{answer}").ticks
                marks |= {t.line: t.met for t in ticks}
            missed = [line for n, _, line in lines if not marks.get(n)]
            return done | {
                "marks": [(category, marks.get(n, False)) for n, category, _ in lines],
                "missed": missed, "reading": result.reading.model_dump(),
            }  # fmt: skip

        def safe_run(index: int) -> dict:
            try:
                return run(index)
            except Exception as error:  # One bad image must not lose a paid run.
                return {"index": index, "kind": rows[index]["document_type"], "failed": repr(error)[:300]}

        with ThreadPoolExecutor(args.workers) as pool:
            done = list(pool.map(safe_run, chosen))

    (DATA / f"{args.save}-details.json").write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    scored = [d for d in done if d.get("marks")]
    by_category: dict[str, list[bool]] = defaultdict(list)
    by_kind: dict[str, list[float]] = defaultdict(list)
    for d in scored:
        by_kind[d["kind"]].append(sum(met for _, met in d["marks"]) / len(d["marks"]))
        for category, met in d["marks"]:
            by_category[category].append(met)
    average = lambda values: round(sum(values) / len(values), 3) if values else None  # noqa: E731
    summary = {
        "images": len(chosen),
        "images_scored": len(scored),
        "checks": sum(len(d["marks"]) for d in scored),
        "checks_skipped": sum(len(re.findall("Rubric ID:", rows[d["index"]]["rubrics"])) - len(d["marks"]) for d in scored),
        "images_without_checks": sum("marks" in d and not d["marks"] for d in done),
        "failed": sum("failed" in d for d in done),
        "could_not_read": sum(bool(d.get("error")) for d in done),
        "second_looks": sum(d.get("looks", 0) > 1 for d in done),
        "average_score": average([s for scores in by_kind.values() for s in scores]),
        "by_document": {k: {"images": len(v), "score": average(v)} for k, v in sorted(by_kind.items())},
        "by_field": {k: {"checks": len(v), "score": average(v)} for k, v in sorted(by_category.items())},
        "reader_dollars": round(reader.spent, 3),
        "judge": args.judge,
        "seconds": round(time.time() - started),
    }
    print(json.dumps(summary, indent=1))
    save_result(args.save, summary) if args.all else None


if __name__ == "__main__":
    main()
