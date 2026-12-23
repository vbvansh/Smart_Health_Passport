"""Tests for the Reader's own checks. The AI itself is measured in evals/."""

import unittest

from passport.documents import Page
from passport.reader import find_problems, quote_is_on_page, read_page
from tests.fakes import FakeAI, lab, medicine, reading

NOTE = Page(1, text="Tab Metformin 500 mg twice daily after food. HbA1c 7.9 %")


class TestReader(unittest.TestCase):
    def test_quote_check_ignores_spacing_but_not_different_numbers(self) -> None:
        self.assertTrue(quote_is_on_page("metformin 500mg  TWICE daily", NOTE.text))
        self.assertFalse(quote_is_on_page("Metformin 850 mg", NOTE.text))
        self.assertFalse(quote_is_on_page("", NOTE.text))

    def test_clean_reading_has_no_problems(self) -> None:
        good = reading(
            medications=[medicine("Metformin", "500 mg", "twice daily")], lab_results=[lab("HbA1c", "7.9", "%")]
        )
        self.assertEqual(find_problems(good, NOTE), [])

    def test_invented_medicine_is_caught(self) -> None:
        problems = find_problems(reading(medications=[medicine("Atorvastatin", "10 mg")]), NOTE)
        self.assertEqual(len(problems), 1)
        self.assertIn("Atorvastatin", problems[0])

    def test_value_that_differs_from_its_quote_is_caught(self) -> None:
        wrong = lab("HbA1c", "9.7", "%", raw_quote="HbA1c 7.9 %")
        self.assertIn("9.7", find_problems(reading(lab_results=[wrong]), NOTE)[0])

    def test_unsure_handwriting_is_sent_back(self) -> None:
        photo = Page(1, image=b"jpeg")
        unsure = reading(medications=[medicine("Glycomet", "500", confidence="low")])
        self.assertEqual(len(find_problems(unsure, photo)), 1)

    def test_second_look_tells_the_ai_what_to_check(self) -> None:
        ai = FakeAI(reading(), reading())
        read_page(ai, NOTE)
        read_page(ai, NOTE, ["The name looks wrong"])
        self.assertNotIn("The name looks wrong", ai.calls[0]["rules"])
        self.assertIn("The name looks wrong", ai.calls[1]["rules"])
        self.assertIn(NOTE.text, ai.calls[1]["text"])


if __name__ == "__main__":
    unittest.main()
