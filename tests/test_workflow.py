"""Tests for the LangGraph loop, using a fake AI."""

import unittest

from passport.ai import AIUnavailable
from passport.documents import Page, UnreadableFile
from passport.workflow import build_page_loop, build_workflow
from tests.fakes import FakeAI, lab, medicine, reading

NOTE = Page(1, text="Metformin 500 mg BD")
GOOD = reading(document_date="2026-01-10", medications=[medicine("Metformin", "500 mg", "BD")])
WRONG = reading(medications=[medicine("Warfarin", "5 mg", "OD")])


def job(upload_id="a", page=NOTE, number=1, count=1):
    def open_page():
        if isinstance(page, Exception):
            raise page
        return page

    return dict(upload_id=upload_id, file_name=f"{upload_id}.txt", number=number, count=count, open_page=open_page)


class TestPageLoop(unittest.TestCase):
    def run_loop(self, *answers, page=NOTE):
        ai = FakeAI(*answers)
        return ai, build_page_loop(ai).invoke({"job": job(page=page)})["results"][0]

    def test_good_reading_is_accepted_after_one_look(self) -> None:
        ai, result = self.run_loop(GOOD)
        self.assertEqual((result.looks, result.missing_quotes, len(ai.calls)), (1, [], 1))

    def test_suspicious_reading_gets_a_second_look(self) -> None:
        ai, result = self.run_loop(WRONG, GOOD)
        self.assertEqual(result.reading, GOOD)
        self.assertIn("Warfarin", ai.calls[1]["rules"])

    def test_loop_stops_and_reports_what_is_still_wrong(self) -> None:
        ai, result = self.run_loop(WRONG, WRONG)
        self.assertEqual((len(ai.calls), result.missing_quotes), (2, ["Warfarin 5 mg OD"]))

    def test_first_reading_is_kept_if_the_second_look_fails(self) -> None:
        _, result = self.run_loop(WRONG, AIUnavailable("busy"))
        self.assertEqual((result.reading, result.error), (WRONG, None))

    def test_damaged_file_becomes_an_error_not_a_crash(self) -> None:
        ai, result = self.run_loop(page=UnreadableFile("It is damaged."))
        self.assertEqual((result.reading, result.error, ai.calls), (None, "It is damaged.", []))


class TestWorkflow(unittest.TestCase):
    def test_many_pages_become_one_passport(self) -> None:
        def answer(form, rules, text, image):
            number = text.split("page-")[1][0]
            return reading(document_date=f"2026-0{number}-01", lab_results=[lab("HbA1c", number, "%")])

        pages = [job("a", Page(i, text=f"HbA1c {i} % page-{i}"), i, 5) for i in range(1, 6)]
        state = build_workflow(FakeAI(*[answer] * 5)).invoke({"patient_id": "p1", "jobs": pages})
        self.assertEqual(sorted(p.page_number for p in state["results"]), [1, 2, 3, 4, 5])
        self.assertEqual(len(state["passport"].lab_results), 5)

    def test_one_bad_file_does_not_lose_the_others(self) -> None:
        jobs = [job("a"), job("b", UnreadableFile("It is damaged."))]
        passport = build_workflow(FakeAI(GOOD)).invoke({"patient_id": "p1", "jobs": jobs})["passport"]
        self.assertEqual(len(passport.medications), 1)
        self.assertIn("b.txt", passport.flagged_issues[0].message)

    def test_nothing_new_to_read_still_rebuilds_the_passport(self) -> None:
        passport = build_workflow(FakeAI()).invoke({"patient_id": "p1", "jobs": []})["passport"]
        self.assertEqual(passport.medications, [])


if __name__ == "__main__":
    unittest.main()
