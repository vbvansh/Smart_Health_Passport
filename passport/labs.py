"""Helpers that turn lab results into numbers that can be compared over time."""

import re
from typing import Literal

from passport.schema import LabResultRecord, LabTrend, TrendPoint

Flag = Literal["normal", "high", "low", "unknown"]

# Different names for the same test. Keys are lower case with only letters and digits.
SAME_TEST = {
    "HbA1c": ["hba1c", "a1c", "glycosylatedhemoglobin", "glycosylatedhaemoglobin", "glycatedhemoglobin",
              "glycatedhaemoglobin", "glycocylatedhemoglobin", "hemoglobina1c", "haemoglobina1c",
              "hba1cglycosylatedhemoglobin", "hba1cglycatedhemoglobin", "hemoglobina1chemoglobintotalinblood"],
    "Fasting glucose": ["fastingbloodsugar", "fbs", "bloodsugarfasting", "glucosefasting", "fastingglucose",
                        "fastingplasmaglucose", "bloodglucosefasting"],
    "Post-meal glucose": ["ppbs", "postprandialbloodsugar", "bloodsugarpp", "glucosepostprandial"],
    "Hemoglobin": ["hemoglobin", "haemoglobin", "hb", "hgb", "hemoglobinhb", "haemoglobinhb"],
    "Creatinine": ["creatinine", "serumcreatinine", "screatinine", "creatinineserum"],
    "Total cholesterol": ["totalcholesterol", "cholesteroltotal", "cholesterol", "serumcholesterol"],
    "LDL cholesterol": ["ldl", "ldlcholesterol", "ldlc", "cholesterolldl"],
    "HDL cholesterol": ["hdl", "hdlcholesterol", "hdlc", "cholesterolhdl"],
    "Triglycerides": ["triglycerides", "triglyceride", "serumtriglycerides", "tg"],
    "TSH": ["tsh", "thyroidstimulatinghormone", "tshultrasensitive", "thyroidstimulatinghormonetsh"],
    "Vitamin D": ["vitamind", "25hydroxyvitamind", "vitamind25hydroxy", "25ohvitamind"],
    "Vitamin B12": ["vitaminb12", "b12"],
    "Weight": ["weight", "wt", "bodyweight"],
    "Pulse": ["pulse", "pulserate", "pr", "heartrate", "hr"],
}  # fmt: skip
_LOOKUP = {alias: name for name, aliases in SAME_TEST.items() for alias in aliases}
BLOOD_PRESSURE = {"bp", "bloodpressure", "bloodpressurebp"}


def test_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def standard_name(name: str) -> str:
    """The common name if we know it, otherwise the name as written."""
    return _LOOKUP.get(test_key(name)) or _LOOKUP.get(test_key(re.sub(r"\(.*?\)|\[.*?\]", "", name))) or name.strip()


def to_number(value: str) -> float | None:
    """Only a plain number counts. '<0.5' or '120/80' are kept as text."""
    text = value.strip().replace(",", "")
    return float(text) if re.fullmatch(r"-?\d+(\.\d+)?", text) else None


def read_range(text: str | None) -> tuple[float | None, float | None] | None:
    """'4.0 - 5.6' becomes (4.0, 5.6) and '< 200' becomes (None, 200.0)."""
    clean = (text or "").replace(",", "").strip()
    clean = re.sub(r"\s*[a-zµ%/][\w%/µ^.]*$", "", clean, flags=re.IGNORECASE).strip("() ")
    number = r"(\d+(?:\.\d+)?)"
    if found := re.fullmatch(rf"{number}\s*(?:-|–|to)\s*{number}", clean, re.IGNORECASE):
        low, high = float(found[1]), float(found[2])
        return (low, high) if low < high else None
    if found := re.fullmatch(rf"(?:<=?|≤|up\s?to|less than|below)\s*{number}", clean, re.IGNORECASE):
        return None, float(found[1])
    if found := re.fullmatch(rf"(?:>=?|≥|more than|above)\s*{number}", clean, re.IGNORECASE):
        return float(found[1]), None
    return None


def flag_from_range(number: float | None, reference_range: str | None) -> Flag:
    limits = read_range(reference_range)
    if number is None or limits is None:
        return "unknown"
    low, high = limits
    if low is not None and number < low:
        return "low"
    if high is not None and number > high:
        return "high"
    return "normal"


def unit_key(unit: str | None) -> str:
    return re.sub(r"\s+", "", (unit or "").casefold()).replace("µ", "u").replace("gm/", "g/")


def build_trends(results: list[LabResultRecord]) -> list[LabTrend]:
    """Group the same test in the same unit, when it was measured on different days."""
    groups: dict[tuple[str, str, bool], dict] = {}
    for r in results:
        if r.numeric_value is None or r.test_date is None:
            continue
        in_urine = "urine" in f"{r.specimen} {r.panel}".casefold()
        days = groups.setdefault((test_key(r.test_name), unit_key(r.unit), in_urine), {})
        days.setdefault(r.test_date, r)

    trends = []
    for days in groups.values():
        if len(days) < 2:
            continue
        ordered = [days[day] for day in sorted(days)]
        first, last = ordered[0].numeric_value, ordered[-1].numeric_value
        change = (last - first) / abs(first) if first else last - first
        trends.append(
            LabTrend(
                test_name=ordered[-1].test_name,
                unit=ordered[-1].unit,
                reference_range=ordered[-1].reference_range,
                direction="steady" if abs(change) < 0.05 else "rising" if change > 0 else "falling",
                points=[
                    TrendPoint(date=r.test_date, value=r.numeric_value, flag=r.flag, record_id=r.id) for r in ordered
                ],
            )
        )
    outside = ("high", "low")
    return sorted(trends, key=lambda t: (t.points[-1].flag not in outside, -len(t.points), t.test_name))
