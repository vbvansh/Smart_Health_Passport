"""Stand-ins for the AI, so tests are free, fast and always give the same answer."""

from passport.reader import PageReading, ReadAllergy, ReadCondition, ReadLabResult, ReadMedication


def reading(**changes) -> PageReading:
    base = dict(
        document_type="prescription",
        is_medical=True,
        document_date=None,
        patient_name=None,
        patient_date_of_birth=None,
        patient_sex="unknown",
        patient_blood_group=None,
        patient_phone=None,
        patient_address=None,
        emergency_contact=None,
        emergency_phone=None,
        facility=None,
        doctor=None,
        no_known_allergies=False,
        medications=[],
        allergies=[],
        lab_results=[],
        conditions=[],
        ordered_tests=[],
        advice=[],
    )
    return PageReading(**(base | changes))


def medicine(name: str, dose: str | None = None, frequency: str | None = None, **changes) -> ReadMedication:
    base = dict(
        name=name,
        generic_name=None,
        generic_is_printed=False,
        dose=dose,
        frequency=frequency,
        timing=None,
        duration=None,
        instructions=None,
        status="active",
        start_date=None,
        end_date=None,
        raw_quote=" ".join(filter(None, [name, dose, frequency])),
        confidence="high",
    )
    return ReadMedication(**(base | changes))


def allergy(substance: str, **changes) -> ReadAllergy:
    base = dict(
        substance=substance,
        reaction=None,
        severity="unknown",
        raw_quote=f"Allergic to {substance}",
        confidence="high",
    )
    return ReadAllergy(**(base | changes))


def lab(test_name: str, value: str, unit: str | None = None, **changes) -> ReadLabResult:
    base = dict(
        test_name=test_name,
        value=value,
        unit=unit,
        reference_range=None,
        flag="unknown",
        panel=None,
        specimen=None,
        test_date=None,
        raw_quote=" ".join(filter(None, [test_name, value, unit])),
        confidence="high",
    )
    return ReadLabResult(**(base | changes))


def condition(name: str, **changes) -> ReadCondition:
    base = dict(
        name=name, kind="diagnosis", status="active", notes=None, raw_quote=name, confidence="high"
    )
    return ReadCondition(**(base | changes))


class FakeAI:
    """Hands out prepared answers in order and remembers what it was asked."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[dict] = []

    def fill(self, form, rules, text, image=None, effort="low"):
        self.calls.append({"form": form, "rules": rules, "text": text, "image": image, "effort": effort})
        answer = self.answers.pop(0)
        if callable(answer):
            answer = answer(form, rules, text, image)
        if isinstance(answer, Exception):
            raise answer
        return answer
