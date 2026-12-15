import copy
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as application  # noqa: E402


class OnboardingHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        application.DATA_DIR = Path(self.temp.name)
        application.DATA_FILE = Path(self.temp.name) / "state.json"
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), application.Handler)
        application.PORT = self.httpd.server_address[1]
        application.state = {
            "config": copy.deepcopy(application.DEFAULT_CONFIG),
            "students": [], "notifications": [], "eventKeys": {},
            "virtualNow": "2026-12-14T06:00:00.000Z", "schemaVersion": 1,
        }
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, method, path, data=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=3)
        if method in {"POST", "PUT"} and data is None:
            data = {}
        body = json.dumps(data).encode("utf-8") if data is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        result = json.loads(payload) if "application/json" in response.getheader("Content-Type", "") else payload
        status = response.status
        connection.close()
        return status, result

    def create_payment(self, payment_id="pay-unique-1"):
        return self.request("POST", "/api/payment", {
            "paymentId": payment_id, "name": "Test Student", "parentName": "Test Parent",
            "parentEmail": "parent@example.com", "parentPhone": "+91 98765 43210",
            "studentPhone": "+91 98765 43211", "cro": "Maya Sharma",
        })

    def test_payment_and_trial_are_idempotent_and_share_the_pipeline(self):
        status, first = self.create_payment()
        self.assertEqual(status, 201)
        self.assertEqual(first["student"]["stage"], "parent_form")
        self.assertEqual(len(first["state"]["notifications"]), 3)
        status, repeated = self.create_payment()
        self.assertEqual(status, 200)
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(len(repeated["state"]["students"]), 1)

        trial = {"idempotencyKey": "trial-click-1", "name": "Trial Student", "parentName": "Trial Parent", "parentEmail": "trial@example.com", "parentPhone": "+91 99999 11111"}
        self.assertEqual(self.request("POST", "/api/trial", trial)[0], 201)
        self.assertEqual(self.request("POST", "/api/trial", trial)[0], 200)
        self.assertEqual(len(self.request("GET", "/api/state")[1]["students"]), 2)

    def test_parent_form_app_link_and_first_login_complete_the_flow(self):
        _, created = self.create_payment()
        student = created["state"]["students"][0]
        token = urlsplit(student["parentLink"]).query.split("=", 1)[1]
        status, details = self.request("GET", f"/api/parent/{token}")
        self.assertEqual(status, 200)
        self.assertEqual(details["studentName"], "Test Student")
        self.assertEqual(self.request("GET", f"/api/parent/{token[:-1]}x")[0], 404)

        status, result = self.request("POST", f"/api/parent/{token}", {
            "parentName": "Updated Parent", "parentPhone": "+91 98765 43210",
            "parentEmail": "updated@example.com", "studentPhone": "+91 90000 00000",
        })
        self.assertEqual(status, 200)
        state = self.request("GET", "/api/state")[1]
        student = state["students"][0]
        self.assertEqual(student["stage"], "app_activation")
        app_token = urlsplit(student["appLink"]).query.split("=", 1)[1]
        activation_messages = [n for n in state["notifications"] if n["type"] == "App download link"]
        self.assertEqual({n["recipient"] for n in activation_messages}, {"+91 98765 43210", "+91 90000 00000"})
        self.assertEqual(self.request("POST", f"/api/activate/{app_token}")[0], 200)
        state = self.request("GET", "/api/state")[1]
        self.assertEqual(state["students"][0]["stage"], "active")
        self.assertIsNotNone(state["students"][0]["firstLoginAt"])
        self.assertEqual(self.request("POST", f"/api/activate/{app_token}")[0], 404)
        self.assertTrue(any(n["type"] == "First login complete (CRO)" for n in state["notifications"]))

    def test_secure_parent_link_expires(self):
        _, created = self.create_payment()
        student = created["state"]["students"][0]
        token = urlsplit(student["parentLink"]).query.split("=", 1)[1]
        application.state["virtualNow"] = application.plus_hours(student["parentTokenExpiresAt"], 0.001)
        self.assertEqual(self.request("GET", f"/api/parent/{token}")[0], 404)

    def test_resend_renews_expired_link_and_rejects_wrong_stage(self):
        _, created = self.create_payment()
        student = created["state"]["students"][0]
        old_token = urlsplit(student["parentLink"]).query.split("=", 1)[1]
        application.state["virtualNow"] = application.plus_hours(student["parentTokenExpiresAt"], 1)
        route = f"/api/students/{student['id']}/resend"
        self.assertEqual(self.request("POST", route, {"step": "app_activation"})[0], 409)
        status, updated = self.request("POST", route, {"step": "parent_form"})
        self.assertEqual(status, 200)
        new_token = urlsplit(updated["students"][0]["parentLink"]).query.split("=", 1)[1]
        self.assertNotEqual(old_token, new_token)
        self.assertEqual(self.request("GET", f"/api/parent/{old_token}")[0], 404)
        self.assertEqual(self.request("GET", f"/api/parent/{new_token}")[0], 200)

    def test_cro_and_student_failures_do_not_fall_back_to_parent(self):
        _, created = self.create_payment()
        student = application.state["students"][0]
        application.state["config"]["outages"] = {"sms": True, "email": True}
        # A CRO email failure with SMS available must not send to the parent.
        application.state["config"]["outages"]["sms"] = False
        note = application.add_notification(application.state, student, "CRO alert", "Email", student["cro"], "Alert", "Private")
        self.assertEqual(note["status"], "failed")
        self.assertFalse(any(n.get("fallbackFor") == note["id"] for n in application.state["notifications"]))
        application.state["config"]["outages"] = {"sms": True, "email": False}
        note = application.add_notification(application.state, student, "Student link", "SMS", student["studentPhone"], "Link", "Private")
        self.assertEqual(note["status"], "failed")
        self.assertFalse(any(n.get("fallbackFor") == note["id"] for n in application.state["notifications"]))

    def test_quiet_hours_defer_due_reminders_until_8am_ist(self):
        application.state["virtualNow"] = "2026-12-14T16:30:00.000Z"  # 10:00 PM IST
        _, created = self.create_payment()
        student_id = created["student"]["id"]
        _, deferred = self.request("POST", "/api/clock/advance", {"hours": 5})
        student = next(item for item in deferred["students"] if item["id"] == student_id)
        self.assertEqual(student["nextReminderAt"], "2026-12-15T02:30:00.000Z")  # 8:00 AM IST
        reminders = [n for n in deferred["notifications"] if n["type"].startswith("Reminder")]
        self.assertEqual(reminders, [])
        _, sent = self.request("POST", "/api/clock/advance", {"hours": 5})
        student = next(item for item in sent["students"] if item["id"] == student_id)
        self.assertEqual(student["reminderCount"], 1)
        reminder = next(n for n in sent["notifications"] if n["type"].startswith("Reminder"))
        self.assertEqual(reminder["createdAt"], "2026-12-15T02:30:00.000Z")

    def test_single_channel_parent_message_can_fall_back(self):
        self.create_payment()
        student = application.state["students"][0]
        application.state["config"]["outages"]["sms"] = True
        note = application.add_notification(application.state, student, "App download link", "SMS",
                                            student["parentPhone"], "Install", "App link")
        fallback = next(n for n in application.state["notifications"] if n.get("fallbackFor") == note["id"])
        self.assertEqual((fallback["recipient"], fallback["status"]), (student["parentEmail"], "delivered"))

    def test_escalation_pause_resume_and_channel_retry_are_visible(self):
        self.request("PUT", "/api/config", {
            "maxReminders": 1, "reminderIntervalHours": 2, "quietStartHour": 9, "quietEndHour": 19,
            "outages": {"sms": True}, "templates": {"parentInvite": "Hi {{studentName}}: {{link}}"},
        })
        _, created = self.create_payment()
        student_id = created["student"]["id"]
        state = self.request("GET", "/api/state")[1]
        self.assertEqual(state["config"]["reminderIntervalHours"], 2)
        invite = next(n for n in state["notifications"] if n["type"] == "Parent onboarding link" and n["channel"] == "Email")
        self.assertIn("Hi Test Student:", invite["body"])
        self.assertTrue(any(n["status"] == "failed" and n["channel"] == "SMS" for n in state["notifications"]))
        self.assertEqual(sum(n["recipient"] == "parent@example.com" and n["status"] == "delivered"
                             for n in state["notifications"]), 1)
        self.assertFalse(any(n.get("fallbackFor") for n in state["notifications"]))
        _, paused = self.request("POST", f"/api/students/{student_id}/pause", {})
        self.assertTrue(paused["students"][0]["paused"])
        _, resumed = self.request("POST", f"/api/students/{student_id}/pause", {})
        self.assertFalse(resumed["students"][0]["paused"])

        application.state["virtualNow"] = "2026-12-14T06:00:00.000Z"  # noon IST
        _, advanced = self.request("POST", "/api/clock/advance", {"hours": 5})
        student = next(item for item in advanced["students"] if item["id"] == student_id)
        self.assertTrue(student["attention"])
        self.assertIsNone(student["nextReminderAt"])
        self.assertTrue(any(n["type"] == "Escalated to CRO" for n in advanced["notifications"]))

        failed = next(n for n in advanced["notifications"] if n["status"] == "failed")
        self.request("PUT", "/api/config", {"outages": {"sms": False}})
        _, retried = self.request("POST", f"/api/notifications/{failed['id']}/retry", {})
        retry = next(n for n in retried["notifications"] if n["id"] == failed["id"])
        self.assertEqual(retry["status"], "delivered")
        self.assertEqual(retry["attempts"], failed["attempts"] + 1)

    def test_state_survives_reload_and_static_app_is_served(self):
        self.create_payment()
        application.save_state(application.state)
        restored = application.load_state()
        self.assertEqual(len(restored["students"]), 1)
        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'id="app"', page)
        self.assertEqual(self.request("GET", "/app.js")[0], 200)
        self.assertEqual(self.request("GET", "/styles.css")[0], 200)
        self.assertEqual(self.request("GET", "/data/state.json")[0], 404)
        self.assertEqual(self.request("GET", "/.git/config")[0], 404)

    def test_initial_state_can_be_created_without_an_existing_store(self):
        application.DATA_FILE.unlink(missing_ok=True)
        fresh = application.load_state()
        self.assertEqual(len(fresh["students"]), 3)
        self.assertTrue(application.DATA_FILE.exists())

    def test_notifications_wait_for_allowed_hours(self):
        application.state["virtualNow"] = "2026-12-14T16:30:00.000Z"  # 10 PM IST
        _, created = self.create_payment()
        notes = created["state"]["notifications"]
        self.assertTrue(all(n["status"] == "queued" for n in notes))
        _, advanced = self.request("POST", "/api/clock/advance", {"hours": 10})
        self.assertTrue(all(n["status"] == "delivered" for n in advanced["notifications"]))
        self.assertTrue(all(n["deliveredAt"] == "2026-12-15T02:30:00.000Z" for n in advanced["notifications"]))

    def finish_learning(self):
        application.state["virtualNow"] = "2026-12-14T06:00:00.000Z"
        _, created = self.create_payment()
        student = created["state"]["students"][0]
        parent = urlsplit(student["parentLink"]).query.split("=", 1)[1]
        self.assertEqual(self.request("POST", f"/api/parent/{parent}", {
            "parentName": "Parent", "parentPhone": student["parentPhone"],
            "parentEmail": student["parentEmail"], "studentPhone": student["studentPhone"],
        })[0], 200)
        student = self.request("GET", "/api/state")[1]["students"][0]
        activation = urlsplit(student["appLink"]).query.split("=", 1)[1]
        status, result = self.request("POST", f"/api/activate/{activation}")
        self.assertEqual(status, 200)
        token = result["learningLink"].split("=", 1)[1]
        for question, answer in (("exam", "No"), ("focus", "Studies"), ("study_goal", "1 hour")):
            status, result = self.request("POST", f"/api/learn/{token}", {"questionId": question, "answer": answer})
            self.assertEqual(status, 200)
        self.assertTrue(result["completed"])
        return student["id"], token

    def test_adaptive_branches_reject_skips_and_pin_tree(self):
        _, created = self.create_payment()
        student = created["state"]["students"][0]
        parent = urlsplit(student["parentLink"]).query.split("=", 1)[1]
        self.request("POST", f"/api/parent/{parent}", {
            "parentName": "Parent", "parentPhone": student["parentPhone"], "parentEmail": student["parentEmail"],
        })
        student = self.request("GET", "/api/state")[1]["students"][0]
        app = urlsplit(student["appLink"]).query.split("=", 1)[1]
        token = self.request("POST", f"/api/activate/{app}")[1]["learningLink"].split("=", 1)[1]
        tree = [{"id": "new", "text": "New question", "options": ["A", "B"], "when": {}}]
        self.assertEqual(self.request("PUT", "/api/config", {"questionTree": tree})[0], 200)
        self.assertEqual(self.request("GET", f"/api/learn/{token}")[1]["question"]["id"], "exam")
        self.assertEqual(self.request("POST", f"/api/learn/{token}", {"questionId": "exam_name", "answer": "JEE"})[0], 409)
        result = self.request("POST", f"/api/learn/{token}", {"questionId": "exam", "answer": "No"})[1]
        self.assertEqual(result["question"]["id"], "focus")
        self.assertEqual(self.request("POST", f"/api/learn/{token}", {"questionId": "focus", "answer": "Invalid"})[0], 409)
        bad = [{"id": "q", "text": "Question", "options": ["A", "B"], "when": {"later": "A"}}]
        self.assertEqual(self.request("PUT", "/api/config", {"questionTree": bad})[0], 400)

    def test_engagement_nudges_sessions_escalation_and_deduplication(self):
        student_id, token = self.finish_learning()
        self.request("PUT", "/api/config", {"engagement": {"studyHours": 4, "parentDelayHours": 2, "inactivityHours": 8}})
        route = f"/api/students/{student_id}/engagement"
        self.assertEqual(self.request("POST", route, {"event": "session_add", "type": "mentor", "hours": 2})[0], 200)
        _, state = self.request("POST", "/api/clock/advance", {"hours": 4})
        self.assertEqual(sum(n["type"] == "Missed session" for n in state["notifications"]), 3)
        self.assertEqual(sum(n["type"] == "Study log due" for n in state["notifications"]), 1)
        _, state = self.request("POST", "/api/clock/advance", {"hours": 4})
        self.assertEqual(sum(n["type"] == "Study log overdue (parent)" for n in state["notifications"]), 1)
        self.assertEqual(sum(n["type"] == "Inactivity escalation (CRO)" for n in state["notifications"]), 1)
        self.request("GET", "/api/state")
        _, state = self.request("GET", "/api/state")
        self.assertEqual(sum(n["type"] == "Missed session" for n in state["notifications"]), 3)
        self.assertEqual(self.request("POST", f"/api/learn/{token}/activity", {"event": "study"})[0], 200)
        self.assertIsNone(application.state["students"][0]["engagement"]["studyCycle"])

    def test_engagement_quiet_hours_and_pause(self):
        student_id, _ = self.finish_learning()
        self.request("PUT", "/api/config", {"engagement": {"studyHours": 4, "parentDelayHours": 2, "inactivityHours": 72}})
        self.request("POST", f"/api/students/{student_id}/pause")
        _, state = self.request("POST", "/api/clock/advance", {"hours": 12})
        self.assertFalse(any(n["type"] == "Study log due" for n in state["notifications"]))
        self.request("POST", f"/api/students/{student_id}/pause")
        _, state = self.request("POST", "/api/clock/advance", {"hours": 1})
        note = next(n for n in state["notifications"] if n["type"] == "Study log due")
        self.assertEqual(note["status"], "queued")
        self.assertEqual(note["scheduledAt"], "2026-12-15T02:30:00.000Z")
        self.request("POST", f"/api/learn/{application.state['students'][0]['learningToken']}/activity", {"event": "study"})
        self.assertEqual(next(n for n in application.state["notifications"] if n["id"] == note["id"])["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
