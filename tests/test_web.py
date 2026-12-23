"""Tests for the website's requests, with a real store and a fake AI."""

import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from passport import web
from passport.translator import BriefSummary
from tests.fakes import FakeAI, medicine, reading

GOOD = reading(document_date="2026-01-10", patient_name="Meera Iyer", medications=[medicine("Metformin", "500 mg", "BD")])


class TestWeb(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.dict(os.environ, {"DATA_FOLDER": folder.name})
        patch.start()
        self.addCleanup(patch.stop)
        web._recent.clear()
        self.client = TestClient(web.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.service = web.app.state.service
        self.service._ai = FakeAI(GOOD, BriefSummary(summary="Short."))

    def visitor(self) -> TestClient:
        return TestClient(web.app)

    def read_all(self, client: TestClient) -> None:
        original = self.service.start_reading
        with mock.patch.object(self.service, "start_reading", lambda patient: original(patient, wait=True)):
            self.assertEqual(client.post("/api/read").json()["state"], "done")

    def test_from_note_to_brief(self) -> None:
        self.assertEqual(self.client.post("/api/notes", json={"text": "Metformin 500 mg BD"}).status_code, 200)
        self.assertEqual(len(self.client.get("/api/passport").json()["unread"]), 1)
        self.read_all(self.client)
        data = self.client.get("/api/passport").json()
        self.assertEqual((data["unread"], data["passport"]["medications"][0]["name"]), ([], "Metformin"))
        brief = self.client.get("/api/brief").json()
        self.assertEqual((brief["who"]["full_name"], brief["brief"]["summary"]), ("Meera Iyer", "Short."))

    def test_visitors_never_see_each_other(self) -> None:
        paper = self.client.post("/api/notes", json={"text": "Metformin 500 mg BD"}).json()["id"]
        other = self.visitor()
        self.assertEqual(other.get("/api/passport").json()["unread"], [])
        self.assertEqual(other.get(f"/api/papers/{paper}/pages/1").status_code, 404)
        self.assertEqual(other.delete(f"/api/papers/{paper}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/papers/{paper}/pages/1").text, "Metformin 500 mg BD")

    def test_shared_link_shows_only_the_brief_and_can_be_switched_off(self) -> None:
        self.client.post("/api/samples/meera")
        shared = self.client.post("/api/share").json()
        self.assertTrue(shared["qr"].startswith("data:image/svg+xml"))
        secret = shared["link"].split("#")[1]
        doctor = self.visitor()
        data = doctor.post("/api/shared", json={"secret": secret}).json()
        self.assertEqual(set(data), {"who", "made_on", "brief"})
        self.assertNotIn("98450", str(data))
        self.assertEqual(doctor.post("/api/shared", json={"secret": secret + "x"}).status_code, 404)
        self.client.delete("/api/share")
        self.assertEqual(doctor.post("/api/shared", json={"secret": secret}).status_code, 404)

    def test_settling_and_reopening_an_issue(self) -> None:
        data = self.client.post("/api/samples/meera").json()
        issue = next(i for i in data["passport"]["flagged_issues"] if i["issue_type"] == "dose_conflict")
        keep = issue["related_records"][0]
        after = self.client.put(f"/api/issues/{issue['id']}", json={"keep": keep}).json()
        self.assertIn(keep, after["current_medicine_ids"])
        self.assertNotIn(issue["related_records"][1], after["current_medicine_ids"])
        self.assertTrue(next(i for i in after["passport"]["flagged_issues"] if i["id"] == issue["id"])["resolved"])
        reopened = self.client.delete(f"/api/issues/{issue['id']}").json()
        self.assertIn(issue["related_records"][1], reopened["current_medicine_ids"])
        self.assertEqual(self.client.put("/api/issues/issue-nope", json={}).status_code, 400)

    def test_form_answers(self) -> None:
        self.client.post("/api/samples/daniel")
        fields = [{"key": "a", "label": "Last name"}, {"key": "b", "label": "Signature"}]
        answers = self.client.post("/api/form-answers", json={"fields": fields}).json()
        self.assertEqual([(a["value"], a["status"]) for a in answers], [("Brooks", "filled"), (None, "yours")])

    def test_bad_files_are_refused(self) -> None:
        answer = self.client.post("/api/papers", files={"file": ("x.pdf", b"MZ\x90\x00\xff\xfe")})
        self.assertEqual(answer.status_code, 400)
        huge = self.client.post("/api/papers", files={"file": ("x.txt", b"a" * 10_200_000)})
        self.assertEqual(huge.status_code, 413)

    def test_other_websites_cannot_press_buttons(self) -> None:
        answer = self.client.delete("/api/passport", headers={"origin": "https://evil.example"})
        self.assertEqual(answer.status_code, 403)

    def test_too_many_requests_are_slowed_down(self) -> None:
        # Inventing a new sender address for every request must not help.
        codes = [
            self.client.delete("/api/share", headers={"x-forwarded-for": f"10.0.0.{n}"}).status_code for n in range(95)
        ]
        self.assertEqual((codes[0], codes[-1]), (200, 429))
        web._recent.clear()
        with mock.patch.object(web, "ON_HTTPS", True):
            codes = [
                self.client.delete("/api/share", headers={"x-forwarded-for": f"10.0.0.{n}"}).status_code
                for n in range(95)
            ]
        self.assertEqual(codes[-1], 429)

    def test_erase_and_safety_headers(self) -> None:
        self.client.post("/api/samples/meera")
        self.client.delete("/api/passport")
        answer = self.client.get("/api/passport")
        self.assertEqual(answer.json()["passport"]["documents"], [])
        self.assertEqual(answer.headers["cache-control"], "no-store")
        self.assertIn("default-src 'self'", answer.headers["content-security-policy"])
        self.assertEqual(self.client.get("/openapi.json").status_code, 404)


if __name__ == "__main__":
    unittest.main()
