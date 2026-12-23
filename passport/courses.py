"""Decides whether a medicine is still being taken."""

from datetime import date, timedelta

from passport.medicines import days_of
from passport.schema import MedicationRecord

SHORT_COURSE = 31  # Days
REFILL_TIME = 180


def end_of_course(medicine: MedicationRecord) -> date | None:
    """The last day, if the paper says how long to take it. None means open-ended."""
    start = medicine.start_date or medicine.recorded_date
    days = days_of(medicine.duration)
    if medicine.end_date or not (start and days):
        return medicine.end_date
    # "5 days" really ends. "3 months" for diabetes usually means "come back for a refill",
    # so a longer course counts as current for another half year.
    return start + timedelta(days=days if days <= SHORT_COURSE else days + REFILL_TIME)


def is_current(medicine: MedicationRecord, today: date) -> bool:
    end = end_of_course(medicine)
    return medicine.status != "stopped" and (end is None or end >= today)
