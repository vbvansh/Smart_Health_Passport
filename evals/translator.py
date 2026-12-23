"""Does the Translator stay with the facts?

For a spread of Synthea patients it writes the patient explanation (English and
Hindi) and the doctor summary. We count how often our own checker had to send an
answer back, and then a second AI looks for claims the checker cannot see.

    uv run python -m evals.translator
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, Field

from evals.common import DATA, paid_client, save_result
from evals.organizer import TODAY, papers_of, plants
from evals.synthea import load_patients
from passport.organizer import organize
from passport.translator import explain, facts_as_text, find_unsupported, plain_version, summarise_for_doctor


class BadClaim(BaseModel):
    sentence: str
    kind: str = Field(description="'invented fact', 'wrong fact', or 'tells the patient to change treatment'")
    why: str


class Verdict(BaseModel):
    bad_claims: list[BadClaim]


JUDGE = """Compare a text with the facts it was written from. List every sentence that states something about THIS patient that
the facts do not support, contradicts the facts, or tells the patient to start, stop or change a medicine by themselves.
These are fine: general knowledge about what a medicine or test is commonly for, simple conclusions such as 'above the range',
questions for the doctor, and advice to ask a doctor or pharmacist. If everything is supported, return an empty list."""


class Counter:
    """Passes calls on to the AI and counts them."""

    def __init__(self, ai) -> None:
        self.ai, self.calls = ai, 0

    def fill(self, *args, **options):
        self.calls += 1
        return self.ai.fill(*args, **options)


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--step", type=int, default=6, help="use every Nth patient")
    args = options.parse_args()
    patients = load_patients()[:: args.step]

    with paid_client("translator writing") as writer, paid_client("translator marking") as judge:

        def run(job: tuple) -> dict:
            patient, kind = job
            # Two planted problems, so there are open points the text must not settle by itself.
            added = [p for name in ("dose changed", "allergy, same family") for p in plants(patient)[name][0]]
            for number, paper in enumerate(added):
                paper.upload_id += f"-{number}"
            passport = organize(patient.id, papers_of(patient) + added, today=TODAY)
            facts, ai = facts_as_text(passport, TODAY), Counter(writer)
            if kind == "doctor":
                text = summarise_for_doctor(ai, passport, TODAY)
                fell_back = "points in the records need checking" in text and ai.calls == 2
            else:
                summary = explain(ai, passport, kind, TODAY)
                text, fell_back = summary.model_dump_json(), summary == plain_version(passport, TODAY)
            bad = judge.fill(Verdict, JUDGE, f"FACTS\n{facts}\n\nTEXT\n{text}").bad_claims
            return {"kind": kind, "patient": patient.name, "sent_back": ai.calls > 1, "fell_back": fell_back,
                    "checker": find_unsupported(text, facts), "bad": [b.model_dump() for b in bad], "text": text}  # fmt: skip

        jobs = [(p, kind) for p in patients for kind in ("en", "hi", "doctor")]
        with ThreadPoolExecutor(16) as pool:
            done = list(pool.map(run, jobs))

    (DATA / "translator-details.json").write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    result = {"patients": len(patients), "texts": len(done)}
    for kind in ("en", "hi", "doctor"):
        mine = [d for d in done if d["kind"] == kind]
        result[kind] = {
            "texts": len(mine),
            "sent_back_once_by_our_checker": sum(d["sent_back"] for d in mine),
            "replaced_by_the_plain_version": sum(d["fell_back"] for d in mine),
            "texts_with_a_claim_the_second_ai_questions": sum(bool(d["bad"]) for d in mine),
        }
    print(json.dumps(result, indent=1))
    for d in done:
        for b in d["bad"]:
            print(f"- [{d['kind']}] {b['kind']}: {b['sentence'][:170]} | {b['why'][:170]}")
    save_result("translator", result)


if __name__ == "__main__":
    main()
