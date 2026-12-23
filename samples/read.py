"""Runs the real agents on the sample papers once and saves what they found.

The website's demo then shows real results instantly, without paying for the AI
on every visit.

    uv run python -m samples.read
"""

import json
from datetime import date
from pathlib import Path

from evals.common import paid_client
from passport.documents import count_pages, load_page, sniff_media_type
from passport.organizer import organize
from passport.translator import explain, summarise_for_doctor
from passport.workflow import build_workflow

FOLDER = Path(__file__).parent
TODAY = date(2026, 12, 24)


def main() -> None:
    with paid_client("sample patients") as ai:
        for name in ("meera", "daniel"):
            jobs = []
            for path in sorted((FOLDER / name).glob("[0-9]*")):
                media_type = sniff_media_type(path.read_bytes())
                count = count_pages(path, media_type)
                for number in range(1, count + 1):
                    jobs.append(
                        dict(upload_id=path.name, file_name=path.name, number=number, count=count,
                             open_page=lambda path=path, kind=media_type, n=number: load_page(path, kind, n))
                    )  # fmt: skip
            state = build_workflow(ai).invoke({"patient_id": name, "jobs": jobs}, {"max_concurrency": 8})
            pages = sorted(state["results"], key=lambda p: (p.upload_id, p.page_number))
            passport = organize(name, pages, today=TODAY)
            saved = {
                "today": TODAY.isoformat(),
                "pages": [p.model_dump(mode="json") for p in pages],
                "summary": summarise_for_doctor(ai, passport, TODAY),
                "explanations": {code: explain(ai, passport, code, TODAY).model_dump() for code in ("en", "hi")},
            }
            (FOLDER / name / "prepared.json").write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")
            print(f"{name}: {len(jobs)} pages, looks {[p.looks for p in pages]}")


if __name__ == "__main__":
    main()
