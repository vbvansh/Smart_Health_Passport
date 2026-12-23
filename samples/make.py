"""Draws the papers of two made-up patients used in the website's demo.

Nobody here is real. Problems are planted on purpose: changed doses, a medicine
from an allergy family, the same painkiller twice, a paper without a date, and a
relative's report mixed into the folder.

    uv run python -m samples.make
"""

from pathlib import Path

from evals.papers import Studio, lab_report, label, letter, prescription

FOLDER = Path(__file__).parent

MEERA = {"Patient": "Mrs. Meera Iyer", "Age / Sex": "54 / F"}


def _lab(day: str, number: str, values: list[tuple], who: dict | None = None) -> dict:
    return {
        "facility": "CityCare Diagnostics", "address": "100 Feet Road, Indiranagar, Bengaluru", "number": f"Report {number}",
        "who": {"Name": "Mrs. Meera Iyer", "DOB": "12/04/1972", "Sex": "Female", "Collected": day, "Sample": "Serum / EDTA blood",
                "Referred by": "Dr. Anand Rao"} | (who or {}),
        "results": [dict(zip(("panel", "name", "value", "unit", "range", "flag"), v, strict=True)) for v in values],
    }  # fmt: skip


def meera(studio: Studio) -> dict[str, bytes]:
    return {
        "01-family-doctor-feb.jpg": studio.photo(prescription({
            "facility": "Sunrise Clinic", "address": "14 Lake View Road, Bengaluru 560038", "doctor": "Dr. Anand Rao",
            "role": "MBBS, MD (General Medicine)", "date": "14/02/2026", "who": MEERA,
            "sections": {"Complaints / Diagnosis": "Type 2 diabetes, Hypertension. BP 150/94, Wt 71 kg"},
            "medicines": [
                {"name": "Tab Glycomet 500 mg", "frequency": "1-0-1", "timing": "after food", "duration": "to continue"},
                {"name": "Tab Telma 40", "frequency": "1-0-0", "timing": "morning", "duration": "to continue"}],
            "advice": "Walk 30 min daily. HbA1c after 3 months.",
        }, 0, handwritten=True), 11),
        "02-blood-test-feb.pdf": studio.pdf(lab_report(_lab("12/02/2026", "CC-20311", [
            ("Diabetes", "HbA1c (Glycosylated Hemoglobin)", "8.4", "%", "4.0 - 5.6", "high"),
            ("Diabetes", "Fasting Blood Sugar", "168", "mg/dL", "70 - 100", "high"),
            ("Kidney", "Creatinine", "0.9", "mg/dL", "0.6 - 1.1", ""),
            ("Lipid Profile", "Total Cholesterol", "228", "mg/dL", "< 200", "high"),
            ("Lipid Profile", "LDL Cholesterol", "142", "mg/dL", "< 100", "high"),
            ("Lipid Profile", "Triglycerides", "188", "mg/dL", "< 150", "high"),
            ("Blood Count", "Hemoglobin", "11.2", "g/dL", "12.0 - 15.0", "low"),
            ("Thyroid", "TSH", "3.1", "uIU/mL", "0.4 - 4.5", "")]), 2)),
        "03-diabetes-specialist-aug.pdf": studio.pdf(prescription({
            "facility": "Lotus Diabetes & Endocrine Centre", "address": "22 Residency Road, Bengaluru", "doctor": "Dr. Kavita Menon",
            "role": "DM (Endocrinology)", "date": "20 Aug 2026",
            "who": {"Patient": "Meera S. Iyer", "DOB": "12 Apr 1972", "Blood group": "B+", "Phone": "+91 98450 00000"},
            "sections": {"Diagnosis": "Type 2 diabetes mellitus; Dyslipidemia; Vitamin D deficiency", "Vitals": "BP 138/86 mmHg, Weight 69 kg"},
            "medicines": [
                {"name": "Metformin SR 1000 mg", "generic": "Metformin 1000 mg", "dose": "1 tablet", "frequency": "1-0-1", "timing": "after food", "duration": "3 months"},
                {"name": "Atorva 10", "generic": "Atorvastatin 10 mg", "dose": "1 tablet", "frequency": "0-0-1", "timing": "bedtime", "duration": "to continue"},
                {"name": "D-Rise 60K", "generic": "Cholecalciferol 60000 IU", "dose": "1 capsule", "frequency": "once a week", "timing": "after lunch", "duration": "8 weeks"}],
            "advice": "Repeat HbA1c and lipid profile in December. Eye check-up once a year.",
        }, 2)),
        "04-blood-test-aug.pdf": studio.pdf(lab_report(_lab("17/08/2026", "CC-27740", [
            ("Diabetes", "HbA1c (Glycosylated Hemoglobin)", "7.6", "%", "4.0 - 5.6", "high"),
            ("Diabetes", "Fasting Blood Sugar", "139", "mg/dL", "70 - 100", "high"),
            ("Kidney", "Creatinine", "1.0", "mg/dL", "0.6 - 1.1", ""),
            ("Lipid Profile", "LDL Cholesterol", "131", "mg/dL", "< 100", "high"),
            ("Blood Count", "Hemoglobin", "11.6", "g/dL", "12.0 - 15.0", "low"),
            ("Vitamins", "Vitamin D (25-OH)", "18", "ng/mL", "30 - 100", "low")]), 2)),
        "05-blood-test-dec.jpg": studio.photo(lab_report(_lab("10/12/2026", "CC-33102", [
            ("Diabetes", "HbA1c (Glycosylated Hemoglobin)", "7.1", "%", "4.0 - 5.6", "high"),
            ("Diabetes", "Fasting Blood Sugar", "124", "mg/dL", "70 - 100", "high"),
            ("Kidney", "Creatinine", "1.0", "mg/dL", "0.6 - 1.1", ""),
            ("Lipid Profile", "LDL Cholesterol", "92", "mg/dL", "< 100", ""),
            ("Blood Count", "Hemoglobin", "11.9", "g/dL", "12.0 - 15.0", "low"),
            ("Vitamins", "Vitamin D (25-OH)", "34", "ng/mL", "30 - 100", "")]), 2), 5),
        "06-dentist-dec.jpg": studio.photo(prescription({
            "facility": "Bright Smile Dental Care", "address": "5 CMH Road, Bengaluru", "doctor": "Dr. Farhan Ali", "role": "BDS, MDS",
            "date": "22/12/2026", "who": {"Patient": "Meera Iyer", "Age / Sex": "54 / F"},
            "sections": {"Diagnosis": "Dental abscess, lower left"},
            "medicines": [
                {"name": "Tab Moxikind-CV 625", "frequency": "1-0-1", "timing": "after food", "duration": "5 days"},
                {"name": "Tab Dolo 650", "frequency": "SOS", "timing": "for pain", "duration": "5 days"}],
            "advice": "Warm salt water rinse. Review after 5 days.",
        }, 1, handwritten=True), 23),
        "07-tablet-box.jpg": studio.photo(label({
            "top": "Crocin Advance", "name": "Paracetamol Tablets IP 500 mg",
            "lines": ["20 tablets", "Adults: 1 to 2 tablets, 3 times a day as needed", "Do not take with other medicines containing paracetamol", "MFG 03/2026   EXP 02/2029"],
        }, "#b91c1c"), 31),
        "08-undated-slip.jpg": studio.photo(prescription({
            "facility": "Shanti Nursing Home", "address": "Old Airport Road, Bengaluru", "doctor": "Dr. R. Pillai", "role": "MBBS, DGO",
            "who": {"Name": "Meera Iyer"}, "medicines": [{"name": "Tab Shelcal 500", "frequency": "0-1-0", "timing": "after lunch"},
                                                         {"name": "Cap Autrin", "frequency": "1-0-0"}],
        }, 3, handwritten=True), 47),
        "09-my-notes.txt": (
            "My notes for the doctor\n\nI am allergic to penicillin. In 2015 I got an itchy rash and my lips swelled up after an injection.\n"
            "My father had a heart attack at 58.\nI had my gall bladder removed in 2011.\n"
            "Lately I feel dizzy when I stand up quickly.\n"
        ).encode(),
        "10-blood-test-husband.jpg": studio.photo(lab_report(_lab("10/12/2026", "CC-33103", [
            ("Kidney", "Creatinine", "1.6", "mg/dL", "0.7 - 1.3", "high"), ("Kidney", "Uric Acid", "8.2", "mg/dL", "3.5 - 7.2", "high")],
            {"Name": "Mr. Suresh Iyer", "DOB": "03/09/1968", "Sex": "Male"}), 2), 53),
    }  # fmt: skip


def daniel(studio: Studio) -> dict[str, bytes]:
    who = {"Patient": "Daniel Brooks", "DOB": "07/22/1961", "Sex": "Male"}

    def panel(day: str, values: list[tuple]) -> dict:
        return {
            "facility": "Lakeside Medical Laboratory", "address": "400 Harbor Ave, Madison, WI", "number": "",
            "who": who | {"Collected": day, "Specimen": "Serum", "Ordering provider": "Laura Chen, MD"},
            "results": [dict(zip(("panel", "name", "value", "unit", "range", "flag"), v, strict=True)) for v in values],
        }  # fmt: skip

    return {
        "01-hospital-discharge.pdf": studio.pdf(letter({
            "facility": "Lakeside Community Hospital", "address": "2100 Shoreline Dr, Madison, WI", "title": "Discharge Summary",
            "who": who | {"Admitted": "09/01/2026", "Discharged": "09/03/2026"}, "doctor": "Laura Chen, MD",
            "sections": {
                "Diagnoses": ["Hypertensive urgency, resolved", "Essential hypertension", "Hyperlipidemia", "Chronic kidney disease stage 3a"],
                "Allergies": "Sulfa drugs (hives, 2009)",
                "Discharge medications": ["Lisinopril 10 mg tablet, take 1 tablet by mouth once daily", "Atorvastatin 40 mg tablet, take 1 tablet at bedtime",
                                          "STOP: Ibuprofen 400 mg"],
                "Vitals at discharge": "BP 142/88 mmHg, Pulse 74, Weight 92 kg",
                "Follow-up": "Primary care in 2 weeks. Repeat kidney function in 3 months. Avoid NSAID pain relievers."},
        }, 0)),
        "02-pharmacy-bottle-nov.jpg": studio.photo(label({
            "top": "MAPLE STREET PHARMACY   (608) 555-0142", "name": "LISINOPRIL 20 MG TABLET",
            "lines": ["BROOKS, DANIEL", "TAKE 1 TABLET BY MOUTH ONCE DAILY", "QTY 30   REFILLS 2", "Dr. L. CHEN", "FILLED 11/02/2026"],
        }, "#1d4ed8"), 7),
        "03-lab-results-may.pdf": studio.pdf(lab_report(panel("05/12/2026", [
            ("Metabolic Panel", "Creatinine", "1.3", "mg/dL", "0.7 - 1.3", ""), ("Metabolic Panel", "Potassium", "4.6", "mmol/L", "3.5 - 5.1", ""),
            ("Metabolic Panel", "Glucose", "101", "mg/dL", "70 - 99", "high"), ("Lipid Panel", "LDL Cholesterol", "161", "mg/dL", "< 100", "high"),
            ("Lipid Panel", "HDL Cholesterol", "41", "mg/dL", "> 40", "")]), 1)),
        "04-lab-results-dec.jpg": studio.photo(lab_report(panel("12/04/2026", [
            ("Metabolic Panel", "Creatinine", "1.5", "mg/dL", "0.7 - 1.3", "high"), ("Metabolic Panel", "Potassium", "5.3", "mmol/L", "3.5 - 5.1", "high"),
            ("Metabolic Panel", "Glucose", "97", "mg/dL", "70 - 99", ""), ("Lipid Panel", "LDL Cholesterol", "96", "mg/dL", "< 100", ""),
            ("Lipid Panel", "HDL Cholesterol", "43", "mg/dL", "> 40", "")]), 1), 19),
        "05-urgent-care-dec.jpg": studio.photo(prescription({
            "facility": "QuickCare Urgent Care", "address": "88 State St, Madison, WI", "doctor": "Peter Novak, PA-C", "role": "",
            "date": "12/21/2026", "who": {"Patient": "Daniel Brooks", "DOB": "07/22/1961", "Allergies": "NKDA"},
            "sections": {"Assessment": "Skin infection, left forearm"},
            "medicines": [{"name": "Bactrim DS", "generic": "Sulfamethoxazole 800 mg + Trimethoprim 160 mg", "dose": "1 tablet", "frequency": "twice daily", "duration": "7 days"},
                          {"name": "Naproxen 500 mg", "dose": "1 tablet", "frequency": "twice daily", "timing": "with food", "duration": "7 days"}],
        }, 0), 29),
        "06-insurance-and-contacts.txt": (
            "Home phone 608-555-0177. Address 17 Birch Lane, Madison, WI 53703.\nEmergency contact: Karen Brooks (wife), 608-555-0178.\n"
            "I smoked until 2010. Father had a stroke at 70.\n"
        ).encode(),
    }  # fmt: skip


def main() -> None:
    with Studio() as studio:
        for name, draw in {"meera": meera, "daniel": daniel}.items():
            folder = FOLDER / name
            folder.mkdir(exist_ok=True)
            for old in folder.glob("*.*"):
                old.unlink() if old.suffix != ".json" else None
            for file_name, content in draw(studio).items():
                (folder / file_name).write_bytes(content)
                print(f"{name}/{file_name}  {len(content) // 1024} KB")


if __name__ == "__main__":
    main()
