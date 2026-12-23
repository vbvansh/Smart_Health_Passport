"""A browser robot that fills a clinic's web form from a passport, then stops.

It types like a person would, page by page, and never presses a submit button.
The window stays open so the patient can check, sign and send the form.

    uv run python -m passport.autofill --sample daniel
    uv run python -m passport.autofill --passport my.json --url https://clinic.example/new-patient
"""

import argparse
import json
from datetime import date
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from passport.ai import AI
from passport.forms import Answer, FormField, fill_form
from passport.organizer import PageResult, organize
from passport.schema import HealthPassport

HERE = Path(__file__).parent
TOOLS = (HERE / "static" / "fill.js").read_text("utf-8")
MAX_FORM_PAGES = 12


def _type(page: Page, field: FormField, answer: Answer) -> bool:
    """Put one answer into its box. Returns False when the box does not accept it."""
    box = page.locator(f'[data-fill-key="{answer.key}"]')
    if field.kind == "radio":
        box = box.nth(field.options.index(answer.value))
        box.check()
        return box.is_checked()
    if field.kind == "checkbox":
        box.check()
        return box.is_checked()
    if field.kind == "select":
        box.select_option(label=answer.value)
        return True
    text = answer.value if field.kind == "textarea" else answer.value.replace("\n", "; ")
    box.fill(text)
    # Some boxes cut long text off. A shortened medicine list is worse than an empty one.
    if box.input_value() != text:
        box.fill("")
        return False
    return True


def fill_page_by_page(
    page: Page, passport: HealthPassport, today: date | None = None, ai: AI | None = None
) -> list[Answer]:
    """Fill every page of the form that is open in the browser."""
    done: list[Answer] = []
    for _ in range(MAX_FORM_PAGES):
        page.evaluate(TOOLS)
        fields = [FormField(**f) for f in page.evaluate("FormTools.readFields(document)")]
        for field, answer in zip(fields, fill_form(fields, passport, today, ai), strict=True):
            if answer.value is not None and not _type(page, field, answer):
                answer.value, answer.status = None, "missing"
                answer.reason = "The answer does not fit in this box. Please fill it in yourself."
            done.append(answer)
        button = page.evaluate_handle("FormTools.nextButton(document) ?? null").as_element()
        if button is None:
            break
        button.click()
        page.wait_for_timeout(200)
    return done


def main() -> None:
    options = argparse.ArgumentParser(description="Fill a clinic form from a passport. Nothing is ever submitted.")
    source = options.add_mutually_exclusive_group(required=True)
    source.add_argument("--sample", choices=["meera", "daniel"])
    source.add_argument("--passport", type=Path, help="a passport saved as JSON")
    options.add_argument("--url", default=(HERE / "static" / "clinics" / "riverside.html").as_uri())
    options.add_argument("--picture", type=Path, help="save a picture of the last page and close")
    args = options.parse_args()

    today = date.today()
    if args.sample:
        saved = json.loads((HERE.parent / "samples" / args.sample / "prepared.json").read_text("utf-8"))
        today = date.fromisoformat(saved["today"])
        passport = organize(args.sample, [PageResult(**p) for p in saved["pages"]], today=today)
    else:
        passport = HealthPassport.model_validate_json(args.passport.read_text("utf-8"))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=bool(args.picture))
        page = browser.new_page()
        page.goto(args.url)
        for answer in fill_page_by_page(page, passport, today):
            print(f"{answer.status:8} {answer.label[:48]:50} {str(answer.value or '')[:60]!r}")
        if args.picture:
            page.screenshot(path=args.picture, full_page=True)
        else:
            input("Check the form in the browser window. Press Enter here to close it.")
        browser.close()


if __name__ == "__main__":
    main()
