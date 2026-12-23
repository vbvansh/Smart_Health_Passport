"""Organizer agent: turns page readings into one clean passport.

This is plain code on purpose. Merging and warnings must give the same answer
every time and be possible to explain, which an AI cannot promise. The passport
is always rebuilt from the readings, so removing a paper also removes its facts.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date
from difflib import SequenceMatcher
from itertools import combinations

from pydantic import BaseModel, Field

from passport.courses import is_current
from passport.labs import (
    BLOOD_PRESSURE,
    build_trends,
    flag_from_range,
    standard_name,
    test_key,
    to_number,
    unit_key,
)
from passport.medicines import (
    clean_name,
    families_of,
    family_of_allergy,
    ingredients_of,
    same_strength,
    strength_of,
    times_a_day,
)
from passport.reader import PageReading, squash
from passport.schema import (
    AllergyRecord,
    ConditionRecord,
    DocumentRecord,
    FlaggedIssue,
    HealthPassport,
    LabResultRecord,
    MedicationRecord,
    PatientProfile,
    SourceReference,
)


class PageResult(BaseModel):
    """What the Reader found on one page, plus what our checks said about it."""

    upload_id: str
    file_name: str
    page_number: int = 1
    page_count: int = 1
    reading: PageReading | None = None
    has_text: bool = False
    missing_quotes: list[str] = Field(default_factory=list)
    looks: int = 1
    error: str | None = None


class Decision(BaseModel):
    """The patient's answer to one flagged issue."""

    note: str = ""
    keep: str | None = None  # Record to keep; the other medicines in the issue are marked stopped.


SAME_CONDITION = {
    "htn": "hypertension",
    "highbloodpressure": "hypertension",
    "essentialhypertension": "hypertension",
    "systemichypertension": "hypertension",
    "t2dm": "type 2 diabetes",
    "dm2": "type 2 diabetes",
    "type2dm": "type 2 diabetes",
    "dmtype2": "type 2 diabetes",
    "type2diabetesmellitus": "type 2 diabetes",
    "diabetesmellitustype2": "type 2 diabetes",
    "typeiidiabetesmellitus": "type 2 diabetes",
    "uri": "upper respiratory infection",
    "urti": "upper respiratory infection",
    "uti": "urinary tract infection",
}
TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "master", "baby", "kumari", "sri"}


def parse_date(text: str | None) -> date | None:
    try:
        found = date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None
    return found if found.year >= 1900 else None


def make_id(kind: str, *parts: object) -> str:
    """A short ID that is always the same for the same facts."""
    return f"{kind}-{hashlib.sha256('|'.join(map(str, parts)).encode()).hexdigest()[:10]}"


def is_same_person(one: str, other: str) -> bool:
    """'M. Iyer' and 'Mrs Meera Iyer' can be the same person. 'Ravi Kumar' cannot."""

    def words(name: str) -> list[str]:
        return [w for w in re.sub(r"[^\w\s]", " ", name.casefold()).split() if w not in TITLES]

    def alike(a: str, b: str) -> bool:
        if len(a) == 1 or len(b) == 1:
            return a[0] == b[0]
        return a == b or SequenceMatcher(None, a, b).ratio() >= 0.8

    short, long = sorted((words(one), words(other)), key=len)
    if not short:
        return True
    left = list(long)
    leaned_on_initial = False
    for word in sorted(short, key=len, reverse=True):  # Full words before initials.
        matches = [w for w in left if alike(word, w)]
        if not matches:
            return False
        best = word if word in matches else max(matches, key=len)
        leaned_on_initial |= len(word) > 1 and len(best) == 1
        left.remove(best)
    # 'Suresh Iyer' is not 'Meera S. Iyer': the S fits, but then 'Meera' is left unexplained.
    if leaned_on_initial and any(len(w) > 1 for w in left):
        return False
    return any(len(w) > 1 for w in short)


def tidy_name(name: str) -> str:
    """'BROOKS, DANIEL' and 'Mr. Daniel Brooks' both become 'Daniel Brooks'."""
    last, comma, first = name.partition(",")
    if comma and first.strip():
        name = f"{first.strip()} {last.strip()}"
    kept = [w for w in name.split() if w.strip(".").casefold() not in TITLES] or name.split()
    text = " ".join(kept)
    return text.title() if text.isupper() or text.islower() else text


def _listed(names: Iterable[str], limit: int = 4) -> str:
    names = list(dict.fromkeys(names))
    shown = ", ".join(names[:limit])
    return f"{shown} and {len(names) - limit} more" if len(names) > limit else shown


def _nice(ingredient: str) -> str:
    return re.sub(r"\b(d3|b12|b6|c|k2)\b", lambda m: m[1].upper(), ingredient)


def _day(day: date | None) -> str:
    return f"{day.day} {day:%b %Y}" if day else "no date"


class _Paper:
    """All pages of one upload, with the details that apply to the whole paper."""

    def __init__(self, pages: list[PageResult]) -> None:
        self.pages = sorted(pages, key=lambda p: p.page_number)
        self.id = pages[0].upload_id
        self.file_name = pages[0].file_name
        readings = [p.reading for p in self.pages if p.reading]
        self.readings = readings
        self.is_medical = any(r.is_medical for r in readings)

        def first(field: str):
            return next((v for r in readings if (v := getattr(r, field)) not in (None, "", "unknown")), None)

        self.date = next((d for r in readings if (d := parse_date(r.document_date))), None)
        self.type = next((r.document_type for r in readings if r.document_type != "other"), "other")
        self.patient_name = first("patient_name")
        self.birth_date = next((d for r in readings if (d := parse_date(r.patient_date_of_birth))), None)
        self.sex = first("patient_sex")
        self.blood_group = first("patient_blood_group")
        self.phone = first("patient_phone")
        self.address = first("patient_address")
        self.emergency_contact = first("emergency_contact")
        self.emergency_phone = first("emergency_phone")
        self.facility = first("facility")
        self.doctor = first("doctor")

    def source(self, page: PageResult, quote: str) -> SourceReference:
        found = quote not in page.missing_quotes if page.has_text else None
        where = f"page {page.page_number}" if page.page_count > 1 else None
        return SourceReference(upload_id=self.id, page_or_section=where, raw_quote=quote, quote_found=found)

    def record(self) -> DocumentRecord:
        return DocumentRecord(
            upload_id=self.id,
            file_name=self.file_name,
            document_type=self.type,
            document_date=self.date,
            facility=self.facility,
            doctor=self.doctor,
            patient_name=self.patient_name,
            advice=[a for r in self.readings for a in r.advice],
        )


class Organizer:
    def __init__(
        self,
        patient_id: str,
        pages: list[PageResult],
        decisions: dict[str, Decision] | None = None,
        edits: PatientProfile | None = None,
        today: date | None = None,
    ) -> None:
        self.patient_id = patient_id
        self.decisions = decisions or {}
        self.edits = edits or PatientProfile()
        self.today = today or date.today()
        self.issues: list[FlaggedIssue] = []
        grouped: dict[str, list[PageResult]] = {}
        for page in pages:
            grouped.setdefault(page.upload_id, []).append(page)
        self.papers = [_Paper(group) for group in grouped.values()]

    def flag(self, kind: str, severity: str, message: str, related: list[str], *key: object) -> None:
        issue_id = make_id("issue", kind, *(key or related))
        decision = self.decisions.get(issue_id)
        self.issues.append(
            FlaggedIssue(
                id=issue_id,
                issue_type=kind,
                severity=severity,
                message=message,
                related_records=related,
                resolved=decision is not None,
                resolution_note=decision.note if decision else None,
            )
        )

    def build(self) -> HealthPassport:
        self._check_pages()
        papers = self._papers_of_this_patient()
        allergies = self._allergies(papers)
        medications = self._medications(papers)
        lab_results = self._lab_results(papers)
        conditions = self._conditions(papers)
        self._check_allergies(allergies, medications)
        self._check_advice(papers, medications)
        self._check_missing_details(papers)
        self._check_unclear(papers)

        order = {"critical": 0, "warning": 1, "info": 2}
        return HealthPassport(
            patient_id=self.patient_id,
            profile=self._profile(papers),
            documents=sorted(
                (p.record() for p in self.papers), key=lambda d: (d.document_date or date.min), reverse=True
            ),
            allergies=allergies,
            medications=medications,
            lab_results=lab_results,
            conditions=conditions,
            trends=build_trends(lab_results),
            flagged_issues=sorted(
                self.issues, key=lambda i: (i.resolved, order[i.severity], i.issue_type != "allergy_risk")
            ),
        )

    # --- Which papers count ---------------------------------------------

    def _check_pages(self) -> None:
        for paper in self.papers:
            broken = [p for p in paper.pages if p.reading is None]
            if broken:
                where = _listed([f"page {p.page_number}" for p in broken]) if len(paper.pages) > 1 else "it"
                self.flag(
                    "unclear_reading", "warning",
                    f"'{paper.file_name}': {where} could not be read. {broken[0].error or ''}".strip(),
                    [paper.id], "broken", paper.id, len(broken),
                )  # fmt: skip
            elif not paper.is_medical:
                self.flag(
                    "other", "info", f"'{paper.file_name}' does not look like a medical paper, so it was not used.",
                    [paper.id], "not-medical", paper.id,
                )  # fmt: skip

    def _papers_of_this_patient(self) -> list[_Paper]:
        """Leave out papers that carry someone else's name until the patient says otherwise."""
        medical = [p for p in self.papers if p.is_medical]
        named = [p for p in medical if p.patient_name]
        if not named:
            return medical
        names = Counter(p.patient_name for p in named)
        owner = self.edits.full_name or max(
            names,
            key=lambda name: (sum(n for other, n in names.items() if is_same_person(name, other)), len(name)),
        )
        kept = []
        for paper in medical:
            if paper.patient_name and not is_same_person(paper.patient_name, owner):
                key = ("person", paper.id)
                self.flag(
                    "identity_mismatch", "critical",
                    f"'{paper.file_name}' is for {paper.patient_name}, but this passport is for {owner}. "
                    "Its facts are left out until you confirm the paper is yours.",
                    [paper.id], *key,
                )  # fmt: skip
                if make_id("issue", "identity_mismatch", *key) not in self.decisions:
                    continue
            kept.append(paper)
        return kept

    def _profile(self, papers: list[_Paper]) -> PatientProfile:
        def common(values: Iterable) -> object | None:
            counted = Counter(v for v in values if v)
            return counted.most_common(1)[0][0] if counted else None

        groups = {re.sub(r"[^ABO+-]", "", str(p.blood_group).upper().replace("POSITIVE", "+").replace("NEGATIVE", "-"))
                  for p in papers if p.blood_group} - {""}  # fmt: skip
        if len(groups) > 1 and not self.edits.blood_group:
            self.flag(
                "other", "critical", f"The papers disagree about the blood group: {_listed(sorted(groups))}.",
                [p.id for p in papers if p.blood_group], "blood", *sorted(groups),
            )  # fmt: skip
        births = {p.birth_date for p in papers if p.birth_date}
        if len(births) > 1 and not self.edits.date_of_birth:
            self.flag(
                "other", "warning", f"The papers disagree about the date of birth: {_listed(map(_day, sorted(births)))}.",
                [p.id for p in papers if p.birth_date], "birth", *sorted(births),
            )  # fmt: skip
        found = PatientProfile(
            full_name=common(tidy_name(p.patient_name) for p in papers if p.patient_name),
            date_of_birth=common(p.birth_date for p in papers),
            sex=common(p.sex for p in papers) or "unknown",
            blood_group=common(p.blood_group for p in papers) if len(groups) <= 1 else None,
            phone=common(p.phone for p in papers),
            address=common(p.address for p in papers),
            emergency_contact=common(p.emergency_contact for p in papers),
            emergency_phone=common(p.emergency_phone for p in papers),
        )
        typed = {k: v for k, v in self.edits.model_dump().items() if v not in (None, "", "unknown")}
        return PatientProfile(**(found.model_dump() | typed))

    # --- Allergies --------------------------------------------------------

    def _allergies(self, papers: list[_Paper]) -> list[AllergyRecord]:
        merged: dict[str, AllergyRecord] = {}
        for paper in papers:
            for page in paper.pages:
                for a in page.reading.allergies if page.reading else []:
                    key = family_of_allergy(a.substance) or "+".join(ingredients_of(a.substance))
                    source = paper.source(page, a.raw_quote)
                    if old := merged.get(key):
                        old.sources.append(source)
                        old.reaction = old.reaction or a.reaction
                        old.severity = a.severity if old.severity == "unknown" else old.severity
                        old.confidence = "high" if "high" in (old.confidence, a.confidence) else old.confidence
                    else:
                        merged[key] = AllergyRecord(
                            id=make_id("allergy", key), substance=a.substance, reaction=a.reaction,
                            severity=a.severity, confidence=a.confidence, sources=[source],
                        )  # fmt: skip
        denying = [p for p in papers if any(r.no_known_allergies for r in p.readings)]
        if merged and denying:
            self.flag(
                "other", "critical",
                f"'{denying[0].file_name}' says there are no known allergies, but other papers list "
                f"{_listed(a.substance for a in merged.values())}. The allergy is kept to be safe.",
                [a.id for a in merged.values()], "no-allergies", *sorted(merged),
            )  # fmt: skip
        return list(merged.values())

    def _check_allergies(self, allergies: list[AllergyRecord], medicines: list[MedicationRecord]) -> None:
        for allergy in allergies:
            family = family_of_allergy(allergy.substance)
            exact = set(ingredients_of(allergy.substance))
            seen = f" ({allergy.reaction})" if allergy.reaction else ""
            for medicine in medicines:
                for ingredient in ingredients_of(medicine.name, medicine.generic_name):
                    families = families_of(ingredient)
                    if ingredient in exact or (family and family in families):
                        reason = f"belongs to the {family} family" if ingredient not in exact else "is the same medicine"
                        severity = "critical" if self._is_current(medicine) else "warning"
                    elif family == "penicillin" and "cephalosporin" in families:
                        reason = "is related to penicillin, and a few people react to both"
                        severity = "warning"
                    else:
                        continue
                    name = medicine.name if ingredient in squash(medicine.name) else f"{medicine.name} ({ingredient})"
                    advice = "Ask a doctor or pharmacist before taking it."
                    if not self._is_current(medicine):
                        advice = f"It was prescribed earlier ({_day(medicine.recorded_date)}). Tell your doctor how you reacted to it."
                    self.flag(
                        "allergy_risk", severity,
                        f"{name} {reason}, and your papers list an allergy to {allergy.substance}{seen}. {advice}",
                        [medicine.id, allergy.id], ingredient, allergy.id,
                    )  # fmt: skip
                    break

    # --- Medicines --------------------------------------------------------

    def _is_current(self, medicine: MedicationRecord) -> bool:
        return is_current(medicine, self.today)

    def _medications(self, papers: list[_Paper]) -> list[MedicationRecord]:
        found: list[MedicationRecord] = []
        for paper in papers:
            for page in paper.pages:
                for m in page.reading.medications if page.reading else []:
                    start, end = parse_date(m.start_date), parse_date(m.end_date)
                    frequency = m.frequency or (m.timing if times_a_day(m.timing) else None)
                    notes = [t for t in (m.timing, m.instructions) if t and t != frequency]
                    found.append(
                        MedicationRecord(
                            name=m.name, generic_name=m.generic_name, generic_is_printed=m.generic_is_printed,
                            dose=m.dose, frequency=frequency, duration=m.duration,
                            instructions="; ".join(notes) or None, status=m.status, recorded_date=paper.date,
                            start_date=start, end_date=None if start and end and end < start else end,
                            prescriber=paper.doctor, confidence=m.confidence,
                            sources=[paper.source(page, m.raw_quote)],
                        )
                    )  # fmt: skip
        groups: dict[tuple[str, ...], list[MedicationRecord]] = {}
        for medicine in found:
            groups.setdefault(ingredients_of(medicine.name, medicine.generic_name), []).append(medicine)

        result = []
        for ingredients, medicines in groups.items():
            merged = self._merge_same_regimen(ingredients, medicines)
            self._check_group(ingredients, merged)
            result += merged
        self._check_shared_ingredients(result)
        result.sort(key=lambda m: (not self._is_current(m), -(m.recorded_date or date.min).toordinal(), m.name))
        return result

    @staticmethod
    def _regimen(medicine: MedicationRecord) -> tuple:
        generic = medicine.generic_name if "+" not in (medicine.generic_name or "") else None
        return strength_of(medicine.dose, medicine.name, generic), times_a_day(medicine.frequency)

    def _merge_same_regimen(
        self, ingredients: tuple[str, ...], medicines: list[MedicationRecord]
    ) -> list[MedicationRecord]:
        """Join entries that say the same thing, newest first, keeping every source."""

        def same_brand(a: MedicationRecord, b: MedicationRecord) -> bool:
            one, other = squash(clean_name(a.name)), squash(clean_name(b.name))
            return one == other or SequenceMatcher(None, one, other).ratio() >= 0.88

        def agree(a: MedicationRecord, b: MedicationRecord) -> bool:
            (strength, times), (other_strength, other_times) = self._regimen(a), self._regimen(b)
            return same_strength(strength, other_strength) and (times == other_times or None in (times, other_times))

        newest_first = sorted(medicines, key=lambda m: m.recorded_date or date.min, reverse=True)
        merged: list[MedicationRecord] = []
        for medicine in newest_first:
            for kept in merged:
                if not same_brand(kept, medicine):
                    continue
                # A newer paper that says "stop" settles every older entry of that brand.
                if agree(kept, medicine) or kept.status == "stopped":
                    kept.sources += medicine.sources
                    for field in ("generic_name", "dose", "frequency", "instructions", "prescriber", "start_date"):
                        if getattr(kept, field) is None:
                            setattr(kept, field, getattr(medicine, field))
                    if kept.start_date and kept.end_date and kept.end_date < kept.start_date:
                        kept.start_date = None
                    if medicine.confidence == "high":
                        kept.confidence = "high"
                    break
            else:
                merged.append(medicine)
        for medicine in merged:
            medicine.id = make_id("med", *ingredients, squash(clean_name(medicine.name)), *self._regimen(medicine))
        return merged

    def _check_group(self, ingredients: tuple[str, ...], medicines: list[MedicationRecord]) -> None:
        """Same ingredient, more than one entry: is it a changed dose or the same medicine twice?"""
        current = [m for m in medicines if self._is_current(m)]
        if len(current) < 2:
            return
        regimens = [self._regimen(m) for m in current]
        strengths_differ = any(not same_strength(a[0], b[0]) for a, b in combinations(regimens, 2))
        times_differ = len({r[1] for r in regimens if r[1]}) > 1

        def describe(m: MedicationRecord) -> str:
            details = " ".join(t for t in (m.dose, m.frequency) if t) or "no dose written"
            return f"{m.name}, {details} ({_day(m.recorded_date)})"

        entries = "; ".join(describe(m) for m in current)
        ids = [m.id for m in current]
        name = " + ".join(ingredients)
        # Painkillers taken "as needed" from two boxes are a doubling risk, not a changed prescription.
        as_needed = any(r[1] == "as needed" for r in regimens)
        if (strengths_differ or times_differ) and not as_needed:
            kind = "dose_conflict"
            message = f"Your papers do not agree on how to take {name}: {entries}. Which one do you take now?"
        else:
            kind = "duplicate"
            message = f"These may be the same medicine ({name}) under different names: {entries}. Taking both could be a double dose."
        self.flag(kind, "warning", message, ids, *ingredients, *sorted(ids))
        self._apply_choice(kind, (*ingredients, *sorted(ids)), current)

    def _apply_choice(self, kind: str, key: tuple, medicines: list[MedicationRecord]) -> None:
        decision = self.decisions.get(make_id("issue", kind, *key))
        if decision and decision.keep in {m.id for m in medicines}:
            for medicine in medicines:
                if medicine.id != decision.keep:
                    medicine.status = "stopped"

    def _check_shared_ingredients(self, medicines: list[MedicationRecord]) -> None:
        """Combination tablets can hide an ingredient that is also taken on its own."""
        by_ingredient: dict[str, dict[tuple, MedicationRecord]] = {}
        for medicine in medicines:
            if self._is_current(medicine):
                ingredients = ingredients_of(medicine.name, medicine.generic_name)
                for ingredient in ingredients:
                    by_ingredient.setdefault(ingredient, {}).setdefault(ingredients, medicine)
        for ingredient, holders in by_ingredient.items():
            if len(holders) > 1:
                found = list(holders.values())
                key = (ingredient, *sorted(m.id for m in found))
                self.flag(
                    "duplicate", "warning",
                    f"{_listed(m.name for m in found)} all contain {_nice(ingredient)}. Together this could be too much."
                    if len(found) > 2 else
                    f"{found[0].name} and {found[1].name} both contain {_nice(ingredient)}. Together this could be too much.",
                    [m.id for m in found], *key,
                )  # fmt: skip
                self._apply_choice("duplicate", key, found)

    # --- Lab results ------------------------------------------------------

    def _lab_results(self, papers: list[_Paper]) -> list[LabResultRecord]:
        results: dict[tuple, LabResultRecord] = {}
        by_test: dict[tuple, dict[str, LabResultRecord]] = {}
        for paper in papers:
            for page in paper.pages:
                for r in page.reading.lab_results if page.reading else []:
                    if not r.test_name.strip() or not r.value.strip():
                        continue
                    day = parse_date(r.test_date) or paper.date
                    source = paper.source(page, r.raw_quote)
                    for name, value, limits in self._split_pressure(r.test_name, r.value, r.reference_range):
                        number = to_number(value)
                        specimen = squash(r.specimen or "")
                        in_urine = "urine" in specimen or "urine" in squash(r.panel or "")
                        unit = "mmHg" if name.startswith("Blood pressure (") else r.unit
                        test = (test_key(name), day, in_urine)
                        key = (*test, squash(value) or value, unit_key(unit))
                        if key in results:
                            if all(s.upload_id != paper.id for s in results[key].sources):
                                results[key].sources.append(source)
                            continue
                        computed = flag_from_range(number, limits)
                        flag = computed if r.flag == "unknown" else r.flag
                        record = LabResultRecord(
                            id=make_id("lab", *key), test_name=name, value=value, numeric_value=number, unit=unit,
                            reference_range=limits, panel=r.panel, specimen=r.specimen, test_date=day, flag=flag,
                            confidence=r.confidence, sources=[source],
                        )  # fmt: skip
                        results[key] = record
                        if "unknown" not in (computed, r.flag) and computed != r.flag:
                            self.flag(
                                "unclear_reading", "warning",
                                f"{name} is {value} {r.unit or ''} and marked {r.flag}, but the printed range is "
                                f"{limits}. One of them may have been misread.".replace("  ", " "),
                                [record.id], "range", record.id,
                            )  # fmt: skip
                        others = by_test.setdefault(test, {})
                        for other_paper, other in others.items():
                            if other_paper != paper.id and day and unit_key(other.unit) == unit_key(unit):
                                self.flag(
                                    "other", "warning",
                                    f"Two papers give different {name} results for {_day(day)}: "
                                    f"{other.value} and {value} {r.unit or ''}".rstrip() + ".",
                                    [other.id, record.id], "lab-conflict", *sorted((other.id, record.id)),
                                )  # fmt: skip
                        others.setdefault(paper.id, record)
        return sorted(results.values(), key=lambda r: -(r.test_date or date.min).toordinal())

    @staticmethod
    def _split_pressure(name: str, value: str, limits: str | None) -> list[tuple[str, str, str | None]]:
        """Blood pressure is two numbers, and each one needs its own trend."""
        pressure = re.fullmatch(r"\s*(\d{2,3})\s*/\s*(\d{2,3})\s*(?:mm\s*hg)?\s*", value, re.IGNORECASE)
        if test_key(name) in BLOOD_PRESSURE and pressure:
            return [
                ("Blood pressure (upper)", pressure[1], None),
                ("Blood pressure (lower)", pressure[2], None),
            ]
        return [(standard_name(name), value.strip(), limits)]

    # --- Conditions -------------------------------------------------------

    def _conditions(self, papers: list[_Paper]) -> list[ConditionRecord]:
        merged: dict[str, ConditionRecord] = {}
        for paper in sorted(papers, key=lambda p: p.date or date.min, reverse=True):
            for page in paper.pages:
                for c in page.reading.conditions if page.reading else []:
                    if re.match(r"(no|nil|denies|without|not)\b", c.name.strip().casefold()):
                        continue  # "No fever" is not a condition.
                    known = SAME_CONDITION.get(squash(c.name))
                    key = squash(known or c.name)
                    source = paper.source(page, c.raw_quote)
                    if old := merged.get(key):
                        old.sources.append(source)
                        old.notes = old.notes or c.notes
                        if old.kind == "symptom" and c.kind == "diagnosis":
                            old.kind = "diagnosis"
                    else:
                        merged[key] = ConditionRecord(
                            id=make_id("condition", key), name=known.capitalize() if known else c.name, kind=c.kind,
                            status=c.status, notes=c.notes, recorded_date=paper.date, confidence=c.confidence,
                            sources=[source],
                        )  # fmt: skip
        return list(merged.values())

    # --- Things a person should look at --------------------------------------

    def _check_advice(self, papers: list[_Paper], medicines: list[MedicationRecord]) -> None:
        """One doctor wrote 'avoid NSAIDs', and another one prescribed naproxen."""
        for paper in papers:
            for advice in (a for r in paper.readings for a in r.advice):
                warned = re.search(r"\b(?:avoid|do not take|don't take|no more)\b(.*)", advice, re.IGNORECASE)
                family = family_of_allergy(warned[1]) if warned else None
                for medicine in medicines if family else []:
                    if any(s.upload_id == paper.id for s in medicine.sources) or not self._is_current(medicine):
                        continue
                    if any(family in families_of(i) for i in ingredients_of(medicine.name, medicine.generic_name)):
                        self.flag(
                            "other", "warning",
                            f"'{paper.file_name}' says: \"{advice}\" But {medicine.name}, from another paper, is an "
                            f"{family}. Ask a doctor or pharmacist about this.".replace("is an sulfa", "is a sulfa")
                            .replace("is an penicillin", "is a penicillin").replace("is an cephalo", "is a cephalo")
                            .replace("is an macro", "is a macro").replace("is an fluoro", "is a fluoro"),
                            [medicine.id, paper.id], "advice", family, medicine.id, paper.id,
                        )  # fmt: skip

    def _check_missing_details(self, papers: list[_Paper]) -> None:
        for paper in papers:
            facts = [r for r in paper.readings if r.medications or r.lab_results or r.conditions]
            dated = [r.test_date for f in facts for r in f.lab_results if r.test_date]
            if facts and not paper.date and not dated and paper.type not in ("pill_bottle", "patient_note"):
                self.flag(
                    "missing_info", "warning",
                    f"'{paper.file_name}' has no date, so we cannot tell if it is still up to date.",
                    [paper.id], "date", paper.id,
                )  # fmt: skip
            vague = [
                m.name
                for r in paper.readings
                for m in r.medications
                if m.status != "stopped"
                and not ((m.frequency or times_a_day(m.timing)) and (m.dose or strength_of(m.name, m.generic_name)))
            ]
            if vague:
                self.flag(
                    "missing_info", "info",
                    f"'{paper.file_name}' does not say how much or how often to take: {_listed(vague)}.",
                    [paper.id], "dose", paper.id, *sorted(set(vague)),
                )  # fmt: skip

    def _check_unclear(self, papers: list[_Paper]) -> None:
        for paper in papers:
            unsure = []
            for page in paper.pages:
                r = page.reading
                if r is None:
                    continue
                facts = (
                    [(m.name, m) for m in r.medications]
                    + [(a.substance, a) for a in r.allergies]
                    + [(f"{t.test_name} {t.value}", t) for t in r.lab_results]
                    + [(c.name, c) for c in r.conditions]
                )
                unsure += [name for name, f in facts if f.confidence == "low" or f.raw_quote in page.missing_quotes]
            if unsure:
                self.flag(
                    "unclear_reading", "warning",
                    f"Please check these against '{paper.file_name}', because they were hard to read: {_listed(unsure)}.",
                    [paper.id], "unsure", paper.id, *sorted(set(unsure)),
                )  # fmt: skip


def organize(
    patient_id: str,
    pages: list[PageResult],
    decisions: dict[str, Decision] | None = None,
    edits: PatientProfile | None = None,
    today: date | None = None,
) -> HealthPassport:
    return Organizer(patient_id, pages, decisions, edits, today).build()
