"""Tests for merging papers into one passport and for every kind of warning."""

import unittest
from datetime import date

from passport.organizer import Decision, PageResult, is_same_person, organize, tidy_name
from passport.schema import PatientProfile
from tests.fakes import allergy, condition, lab, medicine, reading

TODAY = date(2026, 6, 30)


def page(upload_id: str, number: int = 1, of: int = 1, **facts) -> PageResult:
    extra = {k: facts.pop(k) for k in ("has_text", "missing_quotes") if k in facts}
    return PageResult(
        upload_id=upload_id, file_name=f"{upload_id}.jpg", page_number=number, page_count=of,
        reading=reading(**({"document_date": "2026-01-10"} | facts)), **extra,
    )  # fmt: skip


def build(*pages: PageResult, **options):
    return organize("p1", list(pages), today=TODAY, **options)


def kinds(passport) -> list[str]:
    return [i.issue_type for i in passport.flagged_issues]


class TestMedicines(unittest.TestCase):
    def test_same_prescription_twice_becomes_one_entry_with_both_sources(self) -> None:
        passport = build(
            page("a", medications=[medicine("Tab Metformin 500 mg", "1 tablet", "1-0-1")]),
            page("b", medications=[medicine("METFORMIN", "500mg", "twice daily")]),
        )
        self.assertEqual(len(passport.medications), 1)
        self.assertEqual({s.upload_id for s in passport.medications[0].sources}, {"a", "b"})
        self.assertEqual(kinds(passport), [])

    def test_changed_dose_is_flagged_and_the_answer_is_remembered(self) -> None:
        pages = [
            page("old", medications=[medicine("Metformin", "500 mg", "1-0-1")]),
            page("new", document_date="2026-05-01", medications=[medicine("Metformin", "1000 mg", "1-0-1")]),
        ]
        first = build(*pages)
        self.assertEqual(kinds(first), ["dose_conflict"])
        self.assertEqual(first.medications[0].dose, "1000 mg")

        issue = first.flagged_issues[0]
        after = build(*pages, decisions={issue.id: Decision(note="Doctor raised it", keep=first.medications[0].id)})
        self.assertTrue(after.flagged_issues[0].resolved)
        self.assertEqual([(m.dose, m.status) for m in after.medications], [("1000 mg", "active"), ("500 mg", "stopped")])

    def test_two_brands_of_one_medicine_are_a_duplicate(self) -> None:
        passport = build(
            page("a", medications=[medicine("Crocin 650 mg", None, "SOS"), medicine("Dolo 650 mg", None, "SOS")])
        )
        self.assertEqual(kinds(passport), ["duplicate"])
        self.assertIn("paracetamol", passport.flagged_issues[0].message)

    def test_ingredient_hidden_in_a_combination_is_found(self) -> None:
        passport = build(
            page("a", medications=[medicine("Combiflam", "1 tab", "BD"), medicine("Dolo 650 mg", None, "TDS")])
        )
        self.assertEqual(kinds(passport), ["duplicate"])
        self.assertIn("both contain paracetamol", passport.flagged_issues[0].message)

    def test_finished_course_does_not_conflict_with_a_later_one(self) -> None:
        passport = build(
            page("a", medications=[medicine("Amoxicillin", "500 mg", "TDS", duration="5 days")]),
            page("b", document_date="2026-06-29", medications=[medicine("Amoxicillin", "250 mg", "TDS", duration="5 days")]),
        )
        self.assertEqual(kinds(passport), [])

    def test_refill_medicine_still_counts_after_three_months(self) -> None:
        passport = build(
            page("a", medications=[medicine("Glycomet 500 mg", None, "1-0-1", duration="to continue")]),
            page("b", document_date="2026-02-10", medications=[medicine("Metformin 1000 mg", None, "1-0-1", duration="3 months")]),
        )
        self.assertEqual(kinds(passport), ["dose_conflict"])

    def test_bedtime_counts_as_how_often(self) -> None:
        passport = build(page("a", medications=[medicine("Atorva 10", None, None, timing="bedtime")]))
        self.assertEqual((passport.medications[0].frequency, kinds(passport)), ("bedtime", []))

    def test_advice_to_avoid_a_family_is_compared_with_other_papers(self) -> None:
        passport = build(
            page("a", advice=["Avoid NSAID pain relievers."]),
            page("b", document_date="2026-06-28", medications=[medicine("Naproxen 500 mg", None, "BD", duration="7 days")]),
        )
        self.assertIn("Avoid NSAID", passport.flagged_issues[0].message)

    def test_newer_stop_wins_over_older_prescription(self) -> None:
        passport = build(
            page("a", medications=[medicine("Aspirin", "75 mg", "OD")]),
            page("b", document_date="2026-03-01", medications=[medicine("Aspirin", None, None, status="stopped")]),
        )
        self.assertEqual([(m.name, m.status) for m in passport.medications], [("Aspirin", "stopped")])
        self.assertEqual(kinds(passport), [])


class TestAllergies(unittest.TestCase):
    def test_medicine_from_the_same_family_is_critical(self) -> None:
        passport = build(
            page("a", allergies=[allergy("Penicillin", reaction="rash")]),
            page("b", medications=[medicine("Augmentin 625", "625 mg", "BD")]),
        )
        issue = passport.flagged_issues[0]
        self.assertEqual((issue.issue_type, issue.severity), ("allergy_risk", "critical"))
        self.assertIn("rash", issue.message)

    def test_unrelated_medicine_is_not_flagged(self) -> None:
        passport = build(
            page("a", allergies=[allergy("Penicillin")], medications=[medicine("Azithromycin", "500 mg", "OD")])
        )
        self.assertEqual(kinds(passport), [])

    def test_no_known_allergies_against_a_listed_allergy(self) -> None:
        passport = build(page("a", allergies=[allergy("Sulfa")]), page("b", no_known_allergies=True))
        self.assertEqual(len(passport.allergies), 1)
        self.assertEqual(passport.flagged_issues[0].severity, "critical")


class TestLabResults(unittest.TestCase):
    def test_trend_across_reports_with_different_test_names(self) -> None:
        passport = build(
            page("a", lab_results=[lab("Glycosylated Hemoglobin", "8.1", "%", reference_range="4.0 - 5.6")]),
            page("b", document_date="2026-05-02", lab_results=[lab("HbA1c", "7.2", "%", reference_range="<5.7")]),
        )
        trend = passport.trends[0]
        self.assertEqual((trend.test_name, trend.direction), ("HbA1c", "falling"))
        self.assertEqual([(p.value, p.flag) for p in trend.points], [(8.1, "high"), (7.2, "high")])

    def test_blood_and_urine_glucose_are_never_mixed(self) -> None:
        passport = build(
            page("a", lab_results=[lab("Glucose", "95", "mg/dL", specimen="Serum")]),
            page("b", document_date="2026-05-02", lab_results=[lab("Glucose", "15", "mg/dL", specimen="Urine")]),
        )
        self.assertEqual(passport.trends, [])

    def test_same_report_uploaded_twice_counts_once(self) -> None:
        result = lab("TSH", "2.4", "uIU/mL")
        passport = build(page("a", lab_results=[result]), page("b", lab_results=[result]))
        self.assertEqual(len(passport.lab_results), 1)
        self.assertEqual(len(passport.lab_results[0].sources), 2)

    def test_flag_that_does_not_match_the_range_is_a_possible_misreading(self) -> None:
        passport = build(page("a", lab_results=[lab("HbA1c", "9.7", "%", reference_range="4.0-5.6", flag="normal")]))
        self.assertEqual(kinds(passport), ["unclear_reading"])

    def test_two_papers_disagree_about_the_same_day(self) -> None:
        passport = build(page("a", lab_results=[lab("TSH", "2.4", "x")]), page("b", lab_results=[lab("TSH", "4.2", "x")]))
        self.assertEqual(kinds(passport), ["other"])

    def test_blood_pressure_becomes_two_numbers(self) -> None:
        passport = build(
            page("a", lab_results=[lab("BP", "150/95", "mmHg")]),
            page("b", document_date="2026-02-01", lab_results=[lab("Blood Pressure", "130/80", "mmHg")]),
        )
        self.assertEqual([t.direction for t in passport.trends], ["falling", "falling"])


class TestPeopleAndPapers(unittest.TestCase):
    def test_names(self) -> None:
        self.assertTrue(is_same_person("Mrs. Meera Iyer", "IYER MEERA S"))
        self.assertTrue(is_same_person("M. Iyer", "Meera Iyer"))
        self.assertFalse(is_same_person("Meera Iyer", "Ravi Iyer"))
        self.assertFalse(is_same_person("Meera Iyer", "Meera Nair"))
        self.assertFalse(is_same_person("Meera S. Iyer", "Mr. Suresh Iyer"))
        self.assertTrue(is_same_person("Meera S. Iyer", "Meera Sundaram Iyer"))
        self.assertTrue(is_same_person("Mr K. Klein", "Kyla Klein"))
        self.assertEqual({tidy_name(n) for n in ("BROOKS, DANIEL", "Mr. Daniel Brooks")}, {"Daniel Brooks"})

    def test_a_relatives_paper_is_not_mixed_in(self) -> None:
        passport = build(
            page("a", patient_name="Mrs. Meera Iyer"), page("b", patient_name="Meera S. Iyer"),
            page("c", patient_name="Mr. Suresh Iyer", lab_results=[lab("Uric acid", "8.2", "mg/dL")]),
        )  # fmt: skip
        self.assertEqual((passport.lab_results, kinds(passport)), ([], ["identity_mismatch"]))

    def test_someone_elses_paper_is_left_out_until_confirmed(self) -> None:
        pages = [
            page("a", patient_name="Meera Iyer", medications=[medicine("Metformin", "500 mg", "BD")]),
            page("b", patient_name="Meera Iyer"),
            page("c", patient_name="Ravi Kumar", medications=[medicine("Warfarin", "5 mg", "OD")]),
        ]
        passport = build(*pages)
        self.assertEqual([m.name for m in passport.medications], ["Metformin"])
        self.assertEqual(kinds(passport), ["identity_mismatch"])
        confirmed = build(*pages, decisions={passport.flagged_issues[0].id: Decision(note="Mine")})
        self.assertEqual(len(confirmed.medications), 2)

    def test_what_the_patient_typed_wins_over_the_papers(self) -> None:
        passport = build(
            page("a", patient_name="M Iyer", patient_blood_group="O+"),
            edits=PatientProfile(full_name="Meera Iyer", phone="98450 00000"),
        )
        self.assertEqual(passport.profile.full_name, "Meera Iyer")
        self.assertEqual((passport.profile.phone, passport.profile.blood_group), ("98450 00000", "O+"))

    def test_missing_date_and_dose_are_reported(self) -> None:
        passport = build(page("a", document_date=None, medications=[medicine("Metformin")]))
        self.assertEqual(kinds(passport), ["missing_info", "missing_info"])

    def test_unclear_words_and_unread_pages_are_reported(self) -> None:
        broken = PageResult(upload_id="b", file_name="b.pdf", error="It is damaged.")
        passport = build(page("a", medications=[medicine("Glycomet", "500 mg", "BD", confidence="low")]), broken)
        self.assertEqual(sorted(kinds(passport)), ["unclear_reading", "unclear_reading"])

    def test_quote_check_is_recorded_on_the_source(self) -> None:
        passport = build(
            page("a", 2, 3, has_text=True, missing_quotes=["Metformin 500 mg BD"],
                 medications=[medicine("Metformin", "500 mg", "BD")])
        )  # fmt: skip
        source = passport.medications[0].sources[0]
        self.assertEqual((source.page_or_section, source.quote_found), ("page 2", False))

    def test_negative_findings_are_not_conditions(self) -> None:
        passport = build(page("a", conditions=[condition("No fever"), condition("HTN"), condition("Hypertension")]))
        self.assertEqual([c.name for c in passport.conditions], ["Hypertension"])

    def test_rebuilding_gives_exactly_the_same_passport(self) -> None:
        pages = [page("a", medications=[medicine("Metformin", "500 mg", "BD")], lab_results=[lab("TSH", "2", "x")])]
        self.assertEqual(build(*pages), build(*pages))


if __name__ == "__main__":
    unittest.main()
