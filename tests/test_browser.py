"""Tests in a real browser: the website itself, and the form robot.

Skipped when no browser is installed. To install one: uv run playwright install chromium
"""

import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

import uvicorn
from playwright.sync_api import Error, expect, sync_playwright

from passport import web
from passport.autofill import fill_page_by_page
from passport.service import PassportService
from passport.store import PassportStore

FORM_FILL_TIME = 60_000


class TestInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        try:
            cls.browser = cls.playwright.chromium.launch()
        except Error:
            raise unittest.SkipTest("No browser is installed") from None
        cls.addClassCleanup(cls.browser.close)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        patch = mock.patch.dict(os.environ, {"DATA_FOLDER": folder.name})
        patch.start()
        cls.addClassCleanup(patch.stop)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(web.app, port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)

        def stop() -> None:
            server.should_exit = True
            thread.join(10)

        cls.addClassCleanup(stop)
        cls.address = f"http://127.0.0.1:{port}"

    def setUp(self) -> None:
        web._recent.clear()
        context = self.browser.new_context(reduced_motion="reduce")
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.errors: list[str] = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)

    def open_sample(self, number: int = 0) -> None:
        self.page.goto(self.address)
        self.page.get_by_role("button", name="Open this folder").nth(number).click()
        expect(self.page.locator(".issue").first).to_be_visible()

    def test_answering_a_question_updates_the_passport(self) -> None:
        self.open_sample()
        page = self.page
        expect(page.locator(".issue").first).to_contain_text("Allergy danger")
        dose = page.locator(".issue", has_text="Which dose is right?")
        dose.get_by_label("I take Metformin SR 1000 mg").check()
        dose.get_by_role("button", name="Save my answer").click()
        expect(page.get_by_text("Already checked (1)")).to_be_visible()
        page.get_by_role("button", name="Passport", exact=True).click()
        expect(page.get_by_text("Stopped or finished (1)")).to_be_visible()
        page.locator(".fact", has_text="Penicillin").locator(".clip").click()
        expect(page.locator("dialog mark, dialog blockquote").first).to_contain_text("allergic to penicillin")
        self.assertEqual(self.errors, [])

    def test_doctor_opens_the_shared_page_in_another_browser(self) -> None:
        self.open_sample()
        self.page.get_by_role("button", name="For the doctor").click()
        self.page.get_by_role("button", name="Make a link").click()
        link = self.page.locator(".share a").get_attribute("href")
        doctor = self.browser.new_context().new_page()
        self.addCleanup(doctor.context.close)
        doctor.goto(link)
        expect(doctor.locator(".brief h2")).to_have_text("Meera Iyer")
        self.assertNotIn("Suresh", doctor.content())
        self.page.get_by_role("button", name="Switch the link off").click()
        expect(self.page.get_by_role("button", name="Make a link")).to_be_visible()
        doctor.reload()
        expect(doctor.get_by_text("This page is not available")).to_be_visible()

    def test_website_fills_the_four_page_form(self) -> None:
        self.open_sample(1)
        self.page.get_by_role("button", name="Fill a clinic form").click()
        form = self.page.frame_locator("iframe")
        expect(form.get_by_label("First name *")).to_be_visible()
        self.page.get_by_role("button", name="Fill it for me").click()
        expect(self.page.get_by_text("Done. Check every box")).to_be_visible(timeout=FORM_FILL_TIME)
        expect(form.get_by_label("Signature")).to_have_value("")
        self.assertEqual(form.locator("#fn").input_value(), "Daniel")
        self.assertEqual(form.locator("[name=ec]").input_value(), "Karen Brooks")
        self.assertEqual(form.locator("form").get_attribute("data-submitted"), None)
        self.assertEqual(self.errors, [])

    def test_robot_fills_but_never_sends(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        service = PassportService(PassportStore(folder.name))
        passport = service.load_sample("p1", "daniel")
        self.page.goto(f"{self.address}/clinics/riverside.html")
        answers = fill_page_by_page(self.page, passport, service.today("p1"))
        self.assertEqual(self.page.locator("#fn").input_value(), "Daniel")
        self.assertIn("Bactrim", self.page.locator("[name=md]").input_value())
        self.assertFalse(self.page.locator("[name=ag]").is_checked())
        self.assertEqual(self.page.locator(".sent").count(), 0)
        self.assertEqual({a.status for a in answers}, {"filled", "check", "yours", "missing"})

    def test_nothing_on_a_paper_can_run_as_code(self) -> None:
        self.page.goto(self.address)
        self.page.get_by_role("button", name="Write a note").click()
        self.page.get_by_label("Your note").fill("<img src=x onerror=alert(1)><script>alert(2)</script>")
        with mock.patch.object(PassportService, "start_reading", lambda service, patient: service.job(patient)):
            self.page.get_by_role("button", name="Add note").click()
            expect(self.page.get_by_text("1 paper has not been read yet")).to_be_visible()
        self.page.get_by_role("button", name="Papers", exact=True).click()
        expect(self.page.locator(".paper .text")).to_contain_text("<img src=x")
        self.assertEqual(self.page.locator(".paper .text img").count(), 0)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
