"""Loads the 118 computer-made Synthea patients into a simple shape for our evals."""

import csv
import io
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from functools import cache

from evals.common import DATA

ARCHIVE = DATA / "synthea" / "synthea.zip"
# Synthea also records life events ("full-time employment"). Those are not on medical papers.
NOT_MEDICAL = re.compile(
    r"employ|education|labor force|social|partner abuse|violence|medication review|stress|risk activity|housing|"
    r"transport|criminal|refugee|armed forces|not in", re.IGNORECASE,
)  # fmt: skip


@dataclass
class Visit:
    day: date
    medicines: list[dict] = field(default_factory=list)  # name, end
    results: list[dict] = field(default_factory=list)  # name, value, unit, specimen
    conditions: list[str] = field(default_factory=list)


@dataclass
class Patient:
    id: str
    name: str
    birth: date
    sex: str
    address: str
    allergies: list[dict]  # substance, reaction
    visits: list[Visit]  # oldest first


def _plain(text: str) -> str:
    return re.sub(r"\s*\((disorder|finding|situation|substance|organism|procedure|morphologic abnormality|edible)\)", "", text).strip()


@cache
def load_patients() -> list[Patient]:
    if not ARCHIVE.exists():
        raise SystemExit("Synthea is missing. Run: uv run python -m evals.download")
    with zipfile.ZipFile(ARCHIVE) as archive:

        def rows(name: str) -> list[dict]:
            return list(csv.DictReader(io.TextIOWrapper(archive.open(name), encoding="utf-8")))

        visits: dict[str, dict[date, Visit]] = defaultdict(dict)

        def visit(row: dict, column: str) -> Visit:
            day = date.fromisoformat(row[column][:10])
            return visits[row["PATIENT"]].setdefault(day, Visit(day))

        for r in rows("medications.csv"):
            medicines = visit(r, "START").medicines
            if all(m["name"] != r["DESCRIPTION"] for m in medicines):
                end = date.fromisoformat(r["STOP"][:10]) if r["STOP"] else None
                medicines.append({"name": r["DESCRIPTION"], "end": end})
        for r in rows("conditions.csv"):
            if not NOT_MEDICAL.search(r["DESCRIPTION"]):
                visit(r, "START").conditions.append(_plain(r["DESCRIPTION"]))
        for r in rows("observations.csv"):
            if r["CATEGORY"] == "laboratory" and r["TYPE"] == "numeric":
                name, _, rest = r["DESCRIPTION"].partition(" [")
                specimen = (re.search(r"\bin (.*?)(?: by |$)", rest or name) or [None, None])[1]
                visit(r, "DATE").results.append(
                    {"name": name.replace("Hemoglobin A1c/Hemoglobin.total in Blood", "Hemoglobin A1c"),
                     "value": r["VALUE"], "unit": r["UNITS"].strip("{}"), "specimen": specimen}
                )  # fmt: skip
        allergies: dict[str, list[dict]] = defaultdict(list)
        for r in rows("allergies.csv"):
            if "Allergic disposition" not in r["DESCRIPTION"]:
                allergies[r["PATIENT"]].append(
                    {"substance": _plain(r["DESCRIPTION"]), "reaction": _plain(r["DESCRIPTION1"]) or None}
                )
        return [
            Patient(
                id=r["Id"],
                name=re.sub(r"\d+", "", f"{r['FIRST']} {r['LAST']}"),
                birth=date.fromisoformat(r["BIRTHDATE"]),
                sex={"F": "female", "M": "male"}[r["GENDER"]],
                address=f"{r['ADDRESS']}, {r['CITY']}, {r['STATE']} {r['ZIP']}",
                allergies=allergies[r["Id"]],
                visits=[visits[r["Id"]][day] for day in sorted(visits[r["Id"]])],
            )
            for r in rows("patients.csv")
        ]
