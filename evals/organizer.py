"""Does the Organizer catch planted problems, and stay quiet otherwise?

For each Synthea patient we build papers from the real visit history, then plant
one known problem at a time. A plant is caught when the right kind of warning
appears. Any other new warning counts as a false alarm.

    uv run python -m evals.organizer
"""

import json
import os
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

from evals.common import save_result
from evals.synthea import Patient, load_patients
from passport.medicines import ingredients_of
from passport.organizer import SAME_CONDITION, PageResult, organize
from passport.reader import squash
from passport.schema import HealthPassport
from tests.fakes import allergy, condition, lab, medicine, reading

TODAY = date(2026, 12, 24)


def papers_of(patient: Patient) -> list[PageResult]:
    """One paper per visit, exactly as a perfect Reader would have read it."""
    papers = []
    for number, visit in enumerate(patient.visits):
        papers.append(
            PageResult(
                upload_id=f"visit-{number}", file_name=f"visit-{visit.day}.pdf",
                reading=reading(
                    document_date=visit.day.isoformat(), patient_name=patient.name, patient_sex=patient.sex,
                    patient_date_of_birth=patient.birth.isoformat(),
                    medications=[medicine(m["name"], None, "once daily", end_date=m["end"] and m["end"].isoformat())
                                 for m in visit.medicines],
                    lab_results=[lab(r["name"], r["value"], r["unit"], specimen=r["specimen"]) for r in visit.results],
                    conditions=[condition(c) for c in visit.conditions],
                    allergies=[allergy(a["substance"], reaction=a["reaction"]) for a in patient.allergies]
                    if number == 0 else [],
                ),
            )
        )  # fmt: skip
    return papers


def extra(name: str, day: date | None = TODAY - timedelta(days=3), **facts) -> PageResult:
    return PageResult(
        upload_id=f"plant-{name}", file_name=f"{name}.jpg",
        reading=reading(document_date=day and day.isoformat(), **facts),
    )  # fmt: skip


def plants(patient: Patient) -> dict[str, tuple[list[PageResult], str | None]]:
    """Name of the plant -> papers to add, and the kind of warning we expect (None: no warning)."""
    who = {"patient_name": patient.name}
    earlier = TODAY - timedelta(days=60)
    return {
        "dose changed": ([
            extra("rx-1", earlier, **who, medications=[medicine("Tab. Telma 40 mg", "1 tab", "OD")]),
            extra("rx-2", **who, medications=[medicine("TELMISARTAN 80MG", None, "once daily")])], "dose_conflict"),
        "frequency changed": ([
            extra("rx-1", earlier, **who, medications=[medicine("Pregabalin", "75 mg", "0-0-1")]),
            extra("rx-2", **who, medications=[medicine("Pregabalin 75mg Cap", None, "twice daily")])], "dose_conflict"),
        "same medicine, two brands": ([
            extra("rx-1", earlier, **who, medications=[medicine("Febutaz 40 mg", None, "1-0-0", generic_name="Febuxostat")]),
            extra("rx-2", **who, medications=[medicine("Feburic 40mg", None, "OD", generic_name="FEBUXOSTAT 40 MG")])], "duplicate"),
        "hidden in a combination": ([
            extra("rx-1", earlier, **who, medications=[medicine("Glycomet GP 1", "1 tab", "BD",
                                                               generic_name="Glimepiride 1 mg + Metformin 500 mg")]),
            extra("rx-2", **who, medications=[medicine("Amaryl 1 mg", None, "OD")])], "duplicate"),
        "allergy, same family": ([
            extra("note", earlier, **who, allergies=[allergy("Sulfa drugs", reaction="hives")]),
            extra("rx-1", **who, medications=[medicine("Bactrim DS", "1 tab", "BD", duration="5 days")])], "allergy_risk"),
        "allergy, brand name only": ([
            extra("note", earlier, **who, allergies=[allergy("Ampicillin")]),
            extra("rx-1", **who, medications=[medicine("Moxikind-CV 625", "1 tab", "BD", duration="5 days")])], "allergy_risk"),
        "someone else's paper": ([
            extra("other", patient_name="Zubeida Qureshi", medications=[medicine("Colchicine", "0.5 mg", "OD")])],
            "identity_mismatch"),
        "relative with the same surname": ([
            extra("mine", patient_name="{0} {2}. {1}".format(patient.name.split()[0], patient.name.split()[-1], "Q")),
            extra("other", patient_name=f"Mr. Quentin {patient.name.split()[-1]}",
                  medications=[medicine("Colchicine", "0.5 mg", "OD")])], "identity_mismatch"),
        "refill medicine, new dose": ([
            extra("rx-1", TODAY - timedelta(days=130), **who, medications=[medicine("Tenepride 20", None, "1-0-0", generic_name="Teneligliptin", duration="3 months")]),
            extra("rx-2", **who, medications=[medicine("Teneligliptin 40 mg", None, "OD", duration="3 months")])], "dose_conflict"),
        "paper without a date": ([
            extra("undated", None, **who, medications=[medicine("Colchicine", "0.5 mg", "OD")])], "missing_info"),
        "two labs disagree": ([
            extra("lab-1", **who, lab_results=[lab("Ferritin", "18", "ng/mL")]),
            extra("lab-2", **who, lab_results=[lab("Ferritin", "81", "ng/mL")])], "other"),
        "blood group differs": ([
            extra("card-1", **who, patient_blood_group="B+"), extra("card-2", **who, patient_blood_group="O Positive")], "other"),
        "value outside range marked normal": ([
            extra("lab-1", **who, lab_results=[lab("Ferritin", "810", "ng/mL", reference_range="15 - 150", flag="normal")])],
            "unclear_reading"),
        # These must NOT raise a warning.
        "same paper twice": ([
            extra("rx-1", **who, medications=[medicine("Colchicine", "0.5 mg", "1-0-0")]),
            extra("rx-2", **who, medications=[medicine("Tab Colchicine 0.5mg", None, "OD")])], None),
        "finished course, then a new dose": ([
            extra("rx-1", earlier, **who, medications=[medicine("Nitrofurantoin", "50 mg", "BD", duration="5 days")]),
            extra("rx-2", **who, medications=[medicine("Nitrofurantoin", "100 mg", "BD", duration="7 days")])], None),
        "initials instead of the full name": ([
            extra("rx-1", patient_name=f"Mr {patient.name.split()[0][0]}. {patient.name.split()[-1]}",
                  medications=[medicine("Colchicine", "0.5 mg", "OD")])], None),
        "unrelated allergy": ([
            extra("note", earlier, **who, allergies=[allergy("Pollen")]),
            extra("rx-1", **who, medications=[medicine("Colchicine", "0.5 mg", "OD")])], None),
    }  # fmt: skip


def lost_facts(patient: Patient, passport: HealthPassport) -> tuple[int, int]:
    """Count facts that went in, and how many did not come out."""
    results = {(r.test_date, r.value) for r in passport.lab_results}
    medicines = {ingredients_of(m.name) for m in passport.medications}
    names = {c.name.casefold() for c in passport.conditions}
    checks = [
        *((visit.day, r["value"]) in results for visit in patient.visits for r in visit.results),
        *(ingredients_of(m["name"]) in medicines for visit in patient.visits for m in visit.medicines),
        # "Diabetes mellitus type 2" is kept under its everyday name, "Type 2 diabetes".
        *(SAME_CONDITION.get(squash(c), c).casefold() in names for visit in patient.visits for c in visit.conditions),
    ]  # fmt: skip
    return len(checks), checks.count(False)


def check_patient(patient: Patient) -> dict:
    papers = papers_of(patient)
    before = organize(patient.id, papers, today=TODAY)
    known = {i.id for i in before.flagged_issues}
    done = {
        "facts": lost_facts(patient, before),
        "natural": [(i.issue_type, i.message) for i in before.flagged_issues],
        "caught": {}, "false": [], "related": [],
    }  # fmt: skip
    for name, (added, expected) in plants(patient).items():
        after = organize(patient.id, papers + added, today=TODAY)
        new = [i for i in after.flagged_issues if i.id not in known]
        right = [i for i in new if i.issue_type == expected]
        done["caught"][name] = bool(right) if expected else not new
        # A plant can also clash with something already in the history, for example a penicillin
        # allergy with a course of amoxicillin from years ago. Those are listed separately.
        done["related"] += [(name, i.message) for i in right[1:]]
        done["false"] += [(name, i.message) for i in new if i not in right]
    return done


def main() -> None:
    started = time.time()
    caught: dict[str, list[bool]] = defaultdict(list)
    false_alarms: Counter[str] = Counter()
    natural: Counter[str] = Counter()
    examples: dict[str, str] = {}
    facts = lost = 0
    related: list[tuple[str, str]] = []
    # Longest histories first, so no processor core is left with a big one at the end.
    patients = sorted(load_patients(), key=lambda p: -sum(len(v.results) for v in p.visits))
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 4)) as pool:
        for done in pool.map(check_patient, patients):
            facts, lost = facts + done["facts"][0], lost + done["facts"][1]
            for kind, message in done["natural"]:
                natural[kind] += 1
                examples.setdefault(kind, message)
            for name, ok in done["caught"].items():
                caught[name].append(ok)
            related += done["related"]
            for name, message in done["false"]:
                false_alarms[name] += 1
                examples.setdefault(f"false alarm: {name}", message)

    planted = [ok for name, oks in caught.items() for ok in oks if plants(patients[0])[name][1]]
    quiet = [ok for name, oks in caught.items() for ok in oks if not plants(patients[0])[name][1]]
    result = {
        "patients": len(patients),
        "facts_checked": facts,
        "facts_lost": lost,
        "problems_planted": len(planted),
        "problems_caught": sum(planted),
        "harmless_cases": len(quiet),
        "harmless_cases_left_alone": sum(quiet),
        "false_alarms": sum(false_alarms.values()),
        "further_correct_warnings": len(related),
        "by_case": {name: f"{sum(oks)}/{len(oks)}" for name, oks in caught.items()},
        "warnings_in_the_original_histories": dict(natural),
        "seconds": round(time.time() - started, 1),
    }
    print(json.dumps(result, indent=1))
    print("\n".join(f"{k}: {v}" for k, v in examples.items()))
    print("False alarms:", dict(false_alarms))
    print("Further warnings:", *sorted({f"{n}: {m[:150]}" for n, m in related}), sep="\n  ")
    save_result("organizer", result)


if __name__ == "__main__":
    main()
