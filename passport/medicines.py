"""Small, checkable lists about medicines, used by the Organizer.

These are deliberately plain tables instead of AI knowledge: the same paper must
give the same warning every time, and anyone can read and correct the list.
They cover common medicines only and are not a complete drug database.
"""

import re

# Different spellings of the same ingredient.
SAME_INGREDIENT = {
    "acetaminophen": "paracetamol",
    "albuterol": "salbutamol",
    "acetylsalicylic acid": "aspirin",
    "asa": "aspirin",
    "amoxycillin": "amoxicillin",
    "potassium clavulanate": "clavulanic acid",
    "clavulanate potassium": "clavulanic acid",
    "clavulanate": "clavulanic acid",
    "thyroxine": "levothyroxine",
    "l-thyroxine": "levothyroxine",
    "sulphamethoxazole": "sulfamethoxazole",
    "frusemide": "furosemide",
    "sodium valproate": "valproate",
    "divalproex": "valproate",
    "valproic acid": "valproate",
    "cholecalciferol": "vitamin d3",
    "cyanocobalamin": "vitamin b12",
    "mecobalamin": "methylcobalamin",
}

# Common brands, used only when neither the paper nor the Reader names the ingredient.
BRANDS = {
    "crocin": "paracetamol",
    "dolo": "paracetamol",
    "calpol": "paracetamol",
    "tylenol": "paracetamol",
    "combiflam": "ibuprofen + paracetamol",
    "brufen": "ibuprofen",
    "advil": "ibuprofen",
    "motrin": "ibuprofen",
    "aleve": "naproxen",
    "voveran": "diclofenac",
    "ecosprin": "aspirin",
    "disprin": "aspirin",
    "augmentin": "amoxicillin + clavulanic acid",
    "moxikind-cv": "amoxicillin + clavulanic acid",
    "mox": "amoxicillin",
    "amoxil": "amoxicillin",
    "azithral": "azithromycin",
    "zithromax": "azithromycin",
    "taxim-o": "cefixime",
    "zifi": "cefixime",
    "keflex": "cefalexin",
    "bactrim": "sulfamethoxazole + trimethoprim",
    "septran": "sulfamethoxazole + trimethoprim",
    "co-trimoxazole": "sulfamethoxazole + trimethoprim",
    "cotrimoxazole": "sulfamethoxazole + trimethoprim",
    "glycomet": "metformin",
    "glucophage": "metformin",
    "amaryl": "glimepiride",
    "januvia": "sitagliptin",
    "telma": "telmisartan",
    "amlong": "amlodipine",
    "norvasc": "amlodipine",
    "zestril": "lisinopril",
    "prinivil": "lisinopril",
    "atorva": "atorvastatin",
    "lipitor": "atorvastatin",
    "rosuvas": "rosuvastatin",
    "crestor": "rosuvastatin",
    "thyronorm": "levothyroxine",
    "eltroxin": "levothyroxine",
    "synthroid": "levothyroxine",
    "pan": "pantoprazole",
    "pantocid": "pantoprazole",
    "omez": "omeprazole",
    "rantac": "ranitidine",
    "cetzine": "cetirizine",
    "zyrtec": "cetirizine",
    "allegra": "fexofenadine",
    "asthalin": "salbutamol",
    "ventolin": "salbutamol",
    "lasix": "furosemide",
}

FAMILIES = {
    "penicillin": {
        "penicillin", "penicillin g", "penicillin v", "benzylpenicillin", "phenoxymethylpenicillin",
        "amoxicillin", "ampicillin", "piperacillin", "cloxacillin", "dicloxacillin", "flucloxacillin",
        "oxacillin", "nafcillin", "ticarcillin",
    },
    "cephalosporin": {
        "cefalexin", "cephalexin", "cefadroxil", "cefazolin", "cefuroxime", "cefaclor", "cefixime",
        "cefpodoxime", "cefdinir", "ceftriaxone", "cefotaxime", "ceftazidime", "cefepime",
    },
    "sulfa antibiotic": {"sulfamethoxazole", "sulfadiazine", "sulfadoxine", "sulfasalazine"},
    "NSAID painkiller": {
        "aspirin", "ibuprofen", "naproxen", "diclofenac", "aceclofenac", "ketorolac", "indomethacin",
        "indometacin", "mefenamic acid", "piroxicam", "meloxicam", "etoricoxib", "celecoxib",
        "nimesulide", "ketoprofen", "etodolac",
    },
    "macrolide antibiotic": {"azithromycin", "erythromycin", "clarithromycin", "roxithromycin"},
    "fluoroquinolone antibiotic": {
        "ciprofloxacin", "levofloxacin", "ofloxacin", "norfloxacin", "moxifloxacin",
    },
}  # fmt: skip

# More common ingredients, so the Translator's checker can recognise them in a sentence.
OTHER_INGREDIENTS = set(
    "warfarin clopidogrel apixaban rivaroxaban heparin insulin glipizide gliclazide glimepiride pioglitazone "
    "vildagliptin teneligliptin dapagliflozin empagliflozin semaglutide losartan valsartan ramipril enalapril "
    "atenolol metoprolol bisoprolol carvedilol propranolol diltiazem verapamil digoxin amiodarone spironolactone "
    "hydrochlorothiazide chlorthalidone torsemide simvastatin pravastatin fenofibrate montelukast levocetirizine "
    "loratadine budesonide fluticasone prednisolone prednisone dexamethasone hydrocortisone methotrexate "
    "hydroxychloroquine allopurinol febuxostat colchicine tramadol morphine oxycodone hydrocodone gabapentin "
    "pregabalin amitriptyline sertraline fluoxetine escitalopram citalopram duloxetine venlafaxine alprazolam "
    "clonazepam diazepam lorazepam zolpidem risperidone olanzapine quetiapine levetiracetam carbamazepine "
    "phenytoin lamotrigine topiramate donepezil doxycycline metronidazole nitrofurantoin clindamycin vancomycin "
    "fluconazole acyclovir oseltamivir ivermectin albendazole ondansetron domperidone metoclopramide rabeprazole "
    "esomeprazole famotidine lactulose tamsulosin finasteride sildenafil estradiol progesterone".split()
)

# How people write a whole family as an allergy.
FAMILY_WORDS = {
    "penicillin": "penicillin",
    "cephalosporin": "cephalosporin",
    "sulfa": "sulfa antibiotic",
    "sulpha": "sulfa antibiotic",
    "sulfonamide": "sulfa antibiotic",
    "sulphonamide": "sulfa antibiotic",
    "nsaid": "NSAID painkiller",
    "macrolide": "macrolide antibiotic",
    "quinolone": "fluoroquinolone antibiotic",
}

STRENGTH = re.compile(
    r"\d[\d.,]*(?:\s*[/+-]\s*\d[\d.,]*)*\s*(?:mg|mcg|µg|ug|gm|g|ml|iu|units?|unt|u|%|meq|hr|actuat)\b"
    r"(?:\s*/\s*(?:\d[\d.,]*\s*)?(?:ml|mg|hr|actuat|dose|tab))?|%",
    re.IGNORECASE,
)
FORM_WORDS = set(
    "tablet tablets tab tabs capsule capsules cap caps syrup syp suspension susp injection inj solution "
    "oral drops drop cream ointment oint gel lotion spray inhaler puff puffs patch powder sachet topical "
    "nasal ophthalmic eye ear metered dose extended release delayed prolonged film coated chewable "
    "disintegrating dispersible sr er xr cr dr mr od xl la ds dt prefilled syringe pen injector "
    "transdermal system vaginal rectal intravenous subcutaneous t c i".split()
)
SALTS = set(
    "hydrochloride hcl sodium potassium calcium magnesium maleate besylate besilate succinate tartrate "
    "phosphate sulfate sulphate acetate fumarate mesylate citrate bitartrate propionate trihydrate "
    "monohydrate dihydrate hydrobromide".split()
)


def clean_name(name: str) -> str:
    """'Tab. GLYCOMET 500 MG SR' becomes 'glycomet'."""
    text = STRENGTH.sub(" ", re.sub(r"\[.*?\]|\(.*?\)", " ", name.casefold()))
    words = [w.strip(".,-:") for w in text.split()]
    words = [w for w in words if w and w not in FORM_WORDS and not re.fullmatch(r"[\d.,/-]+", w)]
    while len(words) > 1 and words[-1] in SALTS:
        words.pop()
    return " ".join(words)


def ingredients_of(name: str, generic_name: str | None = None) -> tuple[str, ...]:
    """The active ingredients, sorted, so two brands of one medicine compare equal."""
    brand = clean_name(name)
    text = generic_name or BRANDS.get(brand) or BRANDS.get(brand.split(" ")[0] if brand else "") or name
    parts = re.split(r"\s*(?:\+|/|,|&|;|\band\b|\bwith\b)\s*", STRENGTH.sub(" ", text.casefold()))
    found = {SAME_INGREDIENT.get(c, c) for c in (clean_name(part) for part in parts) if c}
    return tuple(sorted(found)) or (brand or name.casefold().strip(),)


def families_of(ingredient: str) -> set[str]:
    return {family for family, members in FAMILIES.items() if ingredient in members}


def family_of_allergy(substance: str) -> str | None:
    text = substance.casefold()
    for word, family in FAMILY_WORDS.items():
        if word in text:
            return family
    for ingredient in ingredients_of(substance):
        # Allergic to one penicillin or one NSAID usually means avoiding the family.
        for family in families_of(ingredient):
            return family
    return None


# --- Strength and frequency, turned into something that can be compared ------

TO_MG = {"mg": 1.0, "g": 1000.0, "gm": 1000.0, "mcg": 0.001, "µg": 0.001, "ug": 0.001}
AMOUNT = re.compile(
    r"(\d[\d.,]*(?:\s*[/+]\s*\d[\d.,]*)*)\s*(mg|mcg|µg|ug|gm|g|ml|iu|units?|unt|%)(?![a-z])", re.IGNORECASE
)


def strength_of(*texts: str | None) -> tuple[tuple[float, ...], str] | None:
    """First strength found in the texts, for example ((500.0,), 'mg'). An empty unit means none was written."""
    for text in texts:
        found = AMOUNT.search(text or "")
        if not found:
            continue
        unit = found[2].casefold()
        numbers = []
        for number in re.split(r"[/+]", found[1]):
            try:
                numbers.append(float(number.replace(",", "").strip().rstrip(".")))
            except ValueError:
                break
        else:
            if unit in TO_MG:
                return tuple(round(n * TO_MG[unit], 6) for n in numbers), "mg"
            return tuple(numbers), "unit" if unit.startswith("un") or unit == "iu" else unit
    for text in texts:  # Indian brands often leave the unit out: "Telma 40", "Dolo 650".
        if found := re.fullmatch(r"[a-z].*?[a-z)]\s*-?(\d{1,4}(?:\.\d+)?)", (text or "").strip(), re.IGNORECASE):
            return (float(found[1]),), ""
    return None


TIMES_A_DAY = [
    (r"\b(sos|prn|as needed|when needed|if needed|when required|as required)\b", "as needed"),
    (r"\b(qid|q\.?i\.?d|four times|4 times|every 6 hours|q6h|6 hourly)\b", 4),
    (r"\b(tds|tid|t\.?i\.?d|t\.?d\.?s|thrice|three times|3 times|every 8 hours|q8h|8 hourly)\b", 3),
    (r"\b(bd|bid|b\.?i\.?d|b\.?d|twice|two times|2 times|every 12 hours|q12h|12 hourly|morning and (night|evening))\b", 2),
    (r"\b(od|qd|hs|once|daily|every day|nightly|at night|at bedtime|bedtime|every morning|every 24 hours|morning|night)\b", 1),
]  # fmt: skip


def same_strength(one: tuple | None, other: tuple | None) -> bool:
    """Unknown matches anything. 'Telma 40' matches '40 mg', and '625' matches '500/125 mg'."""
    if one is None or other is None or one == other:
        return True
    (numbers, unit), (other_numbers, other_unit) = one, other
    if unit and other_unit:
        return False
    a, b = sum(numbers), sum(other_numbers)
    return a == b or round(b * 1000, 3) == a or round(a * 1000, 3) == b


def times_a_day(frequency: str | None) -> int | str | None:
    """'1-0-1', 'BD' and 'twice daily' all become 2. Unknown wording gives None."""
    text = (frequency or "").casefold()
    # Weekly medicines taken daily can be deadly, so these are checked before anything else.
    if weekly := re.search(r"\b(\w+)?\s*(?:times?|days?)?\s*(?:in a|a|per|every|each|in)\s+week\b|\bweekly\b", text):
        return "weekly" if weekly[1] in (None, "once", "one", "1") else f"{weekly[1]} a week"
    if re.search(r"\balternate\b|\bevery other day\b|\balt\b", text):
        return "alternate days"
    if re.search(r"\bmonth(ly)?\b", text) and not re.search(r"\bfor\b", text):
        return "monthly"
    pattern = re.search(r"([\d½]+(?:\s*[-–—+]\s*[\d½]+){2,3})(?!\d)", text)
    if pattern:
        doses = re.split(r"\s*[-–—+]\s*", pattern[1])
        return sum(1 for d in doses if d != "0")
    for words, answer in TIMES_A_DAY:
        if re.search(words, text):
            return answer
    return None


def days_of(duration: str | None) -> int | None:
    """'5 days' becomes 5, '2 weeks' becomes 14. Open-ended wording gives None."""
    found = re.search(r"(\d+)\s*(?:/7|(day|d\b|week|wk|month|mth|year))", (duration or "").casefold())
    if not found:
        return None
    unit = (found[2] or "day")[0]
    return int(found[1]) * {"d": 1, "w": 7, "m": 30, "y": 365}[unit]
