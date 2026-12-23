"""Tests for the medicine tables and the text-to-number helpers."""

import unittest

from passport.medicines import (
    clean_name,
    days_of,
    family_of_allergy,
    ingredients_of,
    same_strength,
    strength_of,
    times_a_day,
)


class TestMedicines(unittest.TestCase):
    def test_names_are_reduced_to_the_medicine_itself(self) -> None:
        for written, expected in {
            "Tab. GLYCOMET 500 MG SR": "glycomet",
            "Metformin hydrochloride 500 MG Oral Tablet": "metformin",
            "Atorvastatin Calcium 10mg": "atorvastatin",
            "Calcium Carbonate 500 mg": "calcium carbonate",
            "24 HR metoprolol succinate 100 MG Extended Release Oral Tablet": "metoprolol",
        }.items():
            self.assertEqual(clean_name(written), expected, written)

    def test_brands_and_spellings_lead_to_the_same_ingredient(self) -> None:
        self.assertEqual(ingredients_of("Crocin 650"), ingredients_of("Acetaminophen 500 mg"))
        self.assertEqual(ingredients_of("Glycomet GP 1", "Metformin 500 mg + Glimepiride 1 mg"),
                         ("glimepiride", "metformin"))
        self.assertEqual(ingredients_of("Augmentin 625 Duo"), ("amoxicillin", "clavulanic acid"))
        self.assertEqual(ingredients_of("Acetaminophen 325 MG / Hydrocodone Bitartrate 7.5 MG Oral Tablet"),
                         ("hydrocodone", "paracetamol"))

    def test_allergy_families(self) -> None:
        self.assertEqual(family_of_allergy("Penicillin"), "penicillin")
        self.assertEqual(family_of_allergy("Amoxicillin"), "penicillin")
        self.assertEqual(family_of_allergy("Sulfa drugs"), "sulfa antibiotic")
        self.assertIsNone(family_of_allergy("Peanuts"))

    def test_strengths(self) -> None:
        self.assertEqual(strength_of("1 g"), strength_of("1000mg"))
        self.assertEqual(strength_of("1 tablet", "Dolo 650 mg"), ((650.0,), "mg"))
        self.assertEqual(strength_of("50 mcg"), ((0.05,), "mg"))
        self.assertEqual(strength_of("500/125 mg"), ((500.0, 125.0), "mg"))
        self.assertIsNone(strength_of("1 tablet", None))

    def test_strengths_without_a_unit(self) -> None:
        self.assertTrue(same_strength(strength_of("Telma 40"), strength_of("40 mg")))
        self.assertTrue(same_strength(strength_of("Thyronorm 50"), strength_of("50 mcg")))
        self.assertTrue(same_strength(strength_of("Moxikind-CV 625"), strength_of("500/125 mg")))
        self.assertFalse(same_strength(strength_of("Telma 40"), strength_of("80 mg")))
        self.assertFalse(same_strength(strength_of("500 mg"), strength_of("1000 mg")))

    def test_frequencies(self) -> None:
        for written, expected in {
            "1-0-1": 2, "1 - 0 - 0": 1, "1-1-1-1": 4, "BD": 2, "twice daily": 2, "TDS after food": 3,
            "once daily": 1, "At bedtime": 1, "every 8 hours": 3, "SOS": "as needed",
            "once a week": "weekly", "once in a week": "weekly", "every week": "weekly",
            "3 times a week": "3 a week", "BD for 2 weeks": 2, "on alternate days": "alternate days",
            "once a month": "monthly", "1 — 0 — ½": 2, "½-0-1 for 1 month": 2, "as directed": None, None: None,
        }.items():  # fmt: skip
            self.assertEqual(times_a_day(written), expected, written)

    def test_durations(self) -> None:
        self.assertEqual([days_of(t) for t in ("5 days", "2 weeks", "x 3 months", "to continue", None)],
                         [5, 14, 90, None, None])


if __name__ == "__main__":
    unittest.main()
