"""Alcovia onboarding demo server. Uses only the Python standard library."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_FILE = DATA_DIR / "state.json"
PORT = int(os.environ.get("PORT", "3000"))
IST = timezone(timedelta(hours=5, minutes=30))
LOCK = threading.RLock()
LIVE_CLOCK = False

DEFAULT_CONFIG = {
    "reminderIntervalHours": 4,
    "quietStartHour": 8,
    "quietEndHour": 20,
    "maxReminders": 3,
    "escalationLabel": "Escalate to CRO and stop automated reminders",
    "outages": {"sms": False, "email": False, "whatsapp": False},
    "templates": {
        "parentInvite": "Hi {{parentName}}, complete {{studentName}}’s secure Alcovia onboarding form: {{link}}",
        "parentReminder": "Reminder {{reminder}}: please complete {{studentName}}’s Alcovia {{step}}: {{link}}",
        "croAssigned": "{{studentName}} has entered onboarding. Parent form link sent to {{parentName}}.",
        "appLink": "{{studentName}} is ready for Alcovia. Install the app and complete first login: {{link}}",
        "firstLogin": "{{studentName}} has installed the app and completed first login.",
    },
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def plus_hours(value: str, hours: float) -> str:
    return (parse_time(value) + timedelta(hours=hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4()}"


def new_token() -> str:
    return secrets.token_urlsafe(32)


def initial_state() -> dict:
    now = now_iso()
    state = {"config": json.loads(json.dumps(DEFAULT_CONFIG)), "students": [], "notifications": [], "eventKeys": {}, "virtualNow": now, "schemaVersion": 1}
    samples = [
        {"name": "Aarav Mehta", "parentName": "Priya Mehta", "parentEmail": "priya.mehta@example.com", "parentPhone": "+91 98765 43210", "studentPhone": "+91 98765 43211", "cro": "Maya Sharma", "stage": "parent_form", "ageHours": 2},
        {"name": "Ananya Rao", "parentName": "Kiran Rao", "parentEmail": "kiran.rao@example.com", "parentPhone": "+91 98111 22334", "studentPhone": "+91 98111 22335", "cro": "Dev Patel", "stage": "app_activation", "ageHours": 7},
        {"name": "Kabir Iyer", "parentName": "Neha Iyer", "parentEmail": "neha.iyer@example.com", "parentPhone": "+91 98900 11223", "studentPhone": "+91 98900 11224", "cro": "Maya Sharma", "stage": "active", "ageHours": 29},
    ]
    for item in samples:
        created = plus_hours(now, -item["ageHours"])
        student = {
            "id": make_id("stu"), "name": item["name"], "parentName": item["parentName"],
            "parentEmail": item["parentEmail"], "parentPhone": item["parentPhone"], "studentPhone": item["studentPhone"],
            "cro": item["cro"], "source": "Payment", "stage": item["stage"], "createdAt": created,
            "stageStartedAt": created, "parentToken": new_token(), "parentTokenExpiresAt": plus_hours(created, 168),
            "appToken": new_token(), "appTokenExpiresAt": plus_hours(created, 168),
            "reminderCount": 1 if item["stage"] == "app_activation" else 0,
            "nextReminderAt": None if item["stage"] == "active" else plus_hours(now, 2 if item["stage"] == "parent_form" else 1),
            "paused": False, "firstLoginAt": plus_hours(now, -4) if item["stage"] == "active" else None,
            "attention": False, "lastReminderAt": plus_hours(now, -3) if item["stage"] == "app_activation" else None,
        }
        state["students"].append(student)
        if student["stage"] == "parent_form":
            link = parent_link(student)
            add_notification(state, student, "Parent onboarding link", "SMS", student["parentPhone"], f"Complete {student['name']}'s onboarding form", link, created)
            add_notification(state, student, "Parent onboarding link", "Email", student["parentEmail"], f"Complete {student['name']}'s onboarding form", link, created)
            add_notification(state, student, "New student assigned", "Email", student["cro"], f"{student['name']} has entered onboarding", "Please follow the student in the admin pipeline.", created)
        elif student["stage"] == "app_activation":
            link = app_link(student)
            add_notification(state, student, "App download link", "SMS", student["parentPhone"], f"Install Alcovia for {student['name']}", link, created)
            add_notification(state, student, "App download link", "SMS", student["studentPhone"], "Your Alcovia app is ready", link, created)
        else:
            add_notification(state, student, "First login complete", "Email", student["cro"], f"{student['name']} is onboarded", "The student has installed the app and logged in for the first time.", student["firstLoginAt"])
    return state


def load_state() -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        state = initial_state()
        save_state(state)
        return state
    loaded = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    loaded["config"] = {**DEFAULT_CONFIG, **loaded.get("config", {})}
    loaded["config"]["outages"] = {**DEFAULT_CONFIG["outages"], **loaded["config"].get("outages", {})}
    loaded["config"]["templates"] = {**DEFAULT_CONFIG["templates"], **loaded["config"].get("templates", {})}
    loaded.setdefault("students", [])
    loaded.setdefault("notifications", [])
    loaded.setdefault("eventKeys", {})
    loaded.setdefault("virtualNow", now_iso())
    return loaded


def save_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = DATA_FILE.with_suffix(f".json.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(DATA_FILE)


def parent_link(student: dict) -> str:
    return f"http://localhost:{PORT}/?parent={student['parentToken']}"


def app_link(student: dict) -> str:
    return f"http://localhost:{PORT}/?activate={student['appToken']}"


def render_template(key: str, student: dict, **extra: object) -> str:
    values = {"studentName": student["name"], "parentName": student["parentName"], "cro": student["cro"], "link": "", "step": "", "reminder": "", **extra}
    template = state["config"].get("templates", {}).get(key, "")
    return re.sub(r"{{\s*(\w+)\s*}}", lambda match: str(values.get(match.group(1), "")), str(template))


def add_notification(store: dict, student: dict, kind: str, channel: str, recipient: str, subject: str, body: str, at: str | None = None, *, fallback_for: str | None = None, allow_fallback: bool = True) -> dict:
    created = at or store["virtualNow"]
    scheduled = next_allowed_at(created, store["config"])
    item = {
        "id": make_id("msg"), "studentId": student["id"], "studentName": student["name"], "type": kind,
        "channel": channel, "recipient": recipient, "subject": subject, "body": body,
        "createdAt": created, "scheduledAt": scheduled, "status": "queued", "attempts": 0, "error": None,
        "allowFallback": allow_fallback,
    }
    if fallback_for:
        item["fallbackFor"] = fallback_for
    store["notifications"].insert(0, item)
    if parse_time(scheduled) <= parse_time(created):
        deliver_notification(store, student, item, scheduled)
    return item


def deliver_notification(store: dict, student: dict, item: dict, at: str) -> None:
    channel = item["channel"]
    down = store["config"]["outages"].get(channel.lower(), False)
    item["attempts"] += 1
    item["status"] = "failed" if down else "delivered"
    item["error"] = f"{channel} provider is in simulated outage" if down else None
    item.pop("retryAt", None)
    if not down:
        item["deliveredAt"] = at
        return
    if item.get("allowFallback", True) and not item.get("fallbackAttempted"):
        fallback_channel = "SMS" if channel.lower() == "email" else "Email"
        # Only use a verified alternate channel for the same recipient.
        fallback_recipient = None
        if channel.lower() == "email" and item["recipient"] == student.get("parentEmail"):
            fallback_recipient = student.get("parentPhone")
        elif channel.lower() == "sms" and item["recipient"] == student.get("parentPhone"):
            fallback_recipient = student.get("parentEmail")
        if fallback_recipient and not store["config"]["outages"].get(fallback_channel.lower(), False):
            item["fallbackAttempted"] = True
            add_notification(store, student, f"{item['type']} (fallback)", fallback_channel, fallback_recipient, item["subject"], item["body"], at, fallback_for=item["id"], allow_fallback=False)
            return
    if item["attempts"] < 3 and not item.get("fallbackAttempted"):
        delay = 5 / 60 if item["attempts"] == 1 else 30 / 60
        item["retryAt"] = next_allowed_at(plus_hours(at, delay), store["config"])


def process_outbox(live: bool = False) -> bool:
    changed = False
    now = parse_time(state["virtualNow"])
    for item in list(state["notifications"]):
        due = item.get("scheduledAt") if item["status"] == "queued" else item.get("retryAt") if item["status"] == "failed" else None
        if not due or parse_time(due) > now:
            continue
        # A restarted worker sends in the next allowed window, never during quiet hours.
        delivery = next_allowed_at(state["virtualNow"] if live else due, state["config"])
        if parse_time(delivery) > now:
            item["scheduledAt" if item["status"] == "queued" else "retryAt"] = delivery
        else:
            student = next((s for s in state["students"] if s["id"] == item["studentId"]), None)
            if student:
                deliver_notification(state, student, item, delivery)
        changed = True
    return changed


def sync_clock() -> None:
    if not LIVE_CLOCK:
        return
    wall = now_iso()
    previous = state.get("clockUpdatedAt", wall)
    elapsed = max(0, (parse_time(wall) - parse_time(previous)).total_seconds())
    state["virtualNow"] = plus_hours(state["virtualNow"], elapsed / 3600)
    state["clockUpdatedAt"] = wall
    changed = process_reminders(live=True)
    changed = process_outbox(live=True) or changed
    if changed:
        save_state(state)


def notify_parent_and_cro(student: dict, kind: str, subject: str, body: str, at: str | None = None) -> None:
    add_notification(state, student, kind, "SMS", student["parentPhone"], subject, body, at)
    if student.get("parentEmail"):
        add_notification(state, student, kind, "Email", student["parentEmail"], subject, body, at)
    add_notification(state, student, f"{kind} (CRO)", "Email", student["cro"], subject, f"{body}\nStudent: {student['name']}", at)


def begin_onboarding(data: dict, source: str, event_key: str) -> tuple[dict, bool]:
    existing_id = state["eventKeys"].get(event_key)
    if existing_id:
        return next((student for student in state["students"] if student["id"] == existing_id), None), True
    student = {
        "id": make_id("stu"), "name": data["name"].strip(), "parentName": data["parentName"].strip(),
        "parentEmail": data["parentEmail"].strip(), "parentPhone": data["parentPhone"].strip(),
        "studentPhone": str(data.get("studentPhone", "")).strip(), "cro": str(data.get("cro") or "Maya Sharma").strip(),
        "source": source, "stage": "parent_form", "createdAt": state["virtualNow"], "stageStartedAt": state["virtualNow"],
        "parentToken": new_token(), "parentTokenExpiresAt": plus_hours(state["virtualNow"], 168),
        "appToken": new_token(), "appTokenExpiresAt": plus_hours(state["virtualNow"], 168),
        "reminderCount": 0, "nextReminderAt": plus_hours(state["virtualNow"], state["config"]["reminderIntervalHours"]),
        "paused": False, "firstLoginAt": None, "attention": False, "lastReminderAt": None,
    }
    state["students"].insert(0, student)
    state["eventKeys"][event_key] = student["id"]
    link = parent_link(student)
    message = render_template("parentInvite", student, link=link)
    add_notification(state, student, "Parent onboarding link", "SMS", student["parentPhone"], f"Complete {student['name']}'s onboarding form", message)
    add_notification(state, student, "Parent onboarding link", "Email", student["parentEmail"], f"Complete {student['name']}'s onboarding form", f"This secure link expires in 7 days. {message}")
    add_notification(state, student, "New student assigned", "Email", student["cro"], f"{student['name']} has entered onboarding", render_template("croAssigned", student, link=link))
    return student, False


def next_allowed_at(value: str, config: dict | None = None) -> str:
    moment = parse_time(value).astimezone(IST)
    config = config or state["config"]
    start = config["quietStartHour"]
    end = config["quietEndHour"]
    if start <= moment.hour < end:
        return value
    if moment.hour < start:
        target = moment.replace(hour=start, minute=0, second=0, microsecond=0)
    else:
        target = (moment + timedelta(days=1)).replace(hour=start, minute=0, second=0, microsecond=0)
    return target.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def process_reminders(live: bool = False) -> bool:
    changed = False
    current = parse_time(state["virtualNow"])
    for student in state["students"]:
        if student.get("paused") or student.get("attention") or student["stage"] == "active" or not student.get("nextReminderAt"):
            continue
        guard = 0
        while student.get("nextReminderAt") and parse_time(student["nextReminderAt"]) <= current and guard < 200:
            guard += 1
            delivery = next_allowed_at(state["virtualNow"] if live else student["nextReminderAt"])
            if parse_time(delivery) > current:
                student["nextReminderAt"] = delivery
                changed = True
                break
            step = "parent form" if student["stage"] == "parent_form" else "app activation"
            token_prefix = "parent" if student["stage"] == "parent_form" else "app"
            if parse_time(student[f"{token_prefix}TokenExpiresAt"]) <= parse_time(delivery):
                student[f"{token_prefix}Token"] = new_token()
                student[f"{token_prefix}TokenExpiresAt"] = plus_hours(delivery, 168)
            link = parent_link(student) if student["stage"] == "parent_form" else app_link(student)
            template = "parentReminder" if student["stage"] == "parent_form" else "appLink"
            body = render_template(template, student, link=link, step=step, reminder=student["reminderCount"] + 1)
            notify_parent_and_cro(student, f"Reminder: {step}", f"Reminder {student['reminderCount'] + 1}: {student['name']}'s {step}", body, delivery)
            student["reminderCount"] += 1
            student["lastReminderAt"] = delivery
            if student["reminderCount"] >= state["config"]["maxReminders"]:
                student["attention"] = True
                student["nextReminderAt"] = None
                add_notification(state, student, "Escalated to CRO", "Email", student["cro"], f"Needs attention: {student['name']}", f"{student['reminderCount']} reminders sent without completing {step}. {state['config']['escalationLabel']}.", delivery)
            else:
                student["nextReminderAt"] = plus_hours(delivery, state["config"]["reminderIntervalHours"])
            changed = True
    return changed


def public_state() -> dict:
    students = []
    for student in state["students"]:
        safe = {key: value for key, value in student.items() if key not in {"parentToken", "appToken"}}
        safe["parentLink"] = parent_link(student)
        safe["appLink"] = app_link(student)
        students.append(safe)
    return {"config": state["config"], "students": students, "notifications": state["notifications"], "virtualNow": state["virtualNow"]}


def student_by_token(field: str, token: str) -> dict | None:
    return next((student for student in state["students"] if secrets.compare_digest(str(student.get(field, "")), str(token or ""))), None)


def valid_email(value: object) -> bool:
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", str(value or "")))


class Handler(BaseHTTPRequestHandler):
    server_version = "AlcoviaDemo/1.0"

    def log_message(self, _format: str, *args: object) -> None:
        # Tokens appear in portal API paths; never write them to logs.
        route = urlsplit(self.path).path
        if route.startswith(("/api/parent/", "/api/activate/")):
            route = route.rsplit("/", 1)[0] + "/[redacted]"
        print(f"[{self.log_date_time_string()}] {self.command} {route}")

    def valid_request(self, mutation: bool = False) -> bool:
        host = self.headers.get("Host", "").lower()
        port = self.server.server_address[1]
        if host not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
            self.send_json(403, {"error": "Use the local application address."})
            return False
        origin = self.headers.get("Origin")
        if mutation and (origin and origin.lower() != f"http://{host}" or self.headers.get_content_type() != "application/json"):
            self.send_json(403, {"error": "A same-origin JSON request is required."})
            return False
        return True

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1_048_576:
            raise ValueError("Request too large.")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw or b"{}")
        except json.JSONDecodeError as error:
            raise ValueError("Request body must be valid JSON.") from error
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object.")
        return value

    def do_GET(self) -> None:
        if not self.valid_request():
            return
        parts = urlsplit(self.path)
        route = unquote(parts.path)
        with LOCK:
            sync_clock()
            if route == "/api/state":
                return self.send_json(200, public_state())
            if route.startswith("/api/parent/"):
                token = route.rsplit("/", 1)[-1]
                student = student_by_token("parentToken", token)
                if not student or parse_time(student["parentTokenExpiresAt"]) < parse_time(state["virtualNow"]) or student["stage"] != "parent_form":
                    return self.send_json(404, {"error": "This onboarding link is invalid, expired, or already completed."})
                return self.send_json(200, {key: student.get(key, "") for key in ("name", "parentName", "parentEmail", "parentPhone", "studentPhone", "parentTokenExpiresAt")} | {"studentName": student["name"], "expiresAt": student["parentTokenExpiresAt"]})
            if route.startswith("/api/activate/"):
                token = route.rsplit("/", 1)[-1]
                student = student_by_token("appToken", token)
                if not student or parse_time(student["appTokenExpiresAt"]) < parse_time(state["virtualNow"]) or student["stage"] != "app_activation":
                    return self.send_json(404, {"error": "This app link is invalid, expired, or already completed."})
                return self.send_json(200, {"studentName": student["name"]})
        return self.serve_static(route)

    def do_POST(self) -> None:
        if not self.valid_request(mutation=True):
            return
        parts = urlsplit(self.path)
        route = unquote(parts.path)
        try:
            data = self.read_json()
            with LOCK:
                sync_clock()
                if route == "/api/payment":
                    return self.create_student(data, "Payment")
                if route == "/api/trial":
                    return self.create_student(data, "Admin trial")
                if route == "/api/clock/advance":
                    try:
                        hours = float(data.get("hours", 0))
                    except (TypeError, ValueError):
                        hours = 0
                    if not 0 < hours <= 24 * 365:
                        return self.send_json(400, {"error": "Advance time by a positive number of hours."})
                    state["virtualNow"] = plus_hours(state["virtualNow"], hours)
                    process_reminders()
                    process_outbox()
                    save_state(state)
                    return self.send_json(200, public_state())
                if route == "/api/config":
                    return self.send_json(405, {"error": "Use PUT to update settings."})
                if route.startswith("/api/parent/"):
                    return self.submit_parent(route.rsplit("/", 1)[-1], data)
                if route.startswith("/api/activate/"):
                    return self.complete_login(route.rsplit("/", 1)[-1])
                if route.startswith("/api/students/"):
                    return self.student_action(route, data)
                if route.startswith("/api/notifications/") and route.endswith("/retry"):
                    return self.retry_notification(route.split("/")[3])
        except ValueError as error:
            return self.send_json(400, {"error": str(error)})
        except Exception as error:  # Return actionable diagnostics while keeping the server alive.
            print(f"Request failed: {error}")
            return self.send_json(500, {"error": str(error) or "Unexpected server error."})
        return self.send_json(404, {"error": "API route not found."})

    def do_PUT(self) -> None:
        if not self.valid_request(mutation=True):
            return
        route = unquote(urlsplit(self.path).path)
        if route != "/api/config":
            return self.send_json(404, {"error": "API route not found."})
        try:
            data = self.read_json()
            with LOCK:
                sync_clock()
                config = {**state["config"], **data}
                config["outages"] = {**state["config"]["outages"], **(data.get("outages") or {})}
                config["templates"] = {**state["config"]["templates"], **(data.get("templates") or {})}
                try:
                    config["reminderIntervalHours"] = int(config["reminderIntervalHours"])
                    config["maxReminders"] = int(config["maxReminders"])
                    config["quietStartHour"] = int(config["quietStartHour"])
                    config["quietEndHour"] = int(config["quietEndHour"])
                except (TypeError, ValueError):
                    return self.send_json(400, {"error": "Reminder settings must be whole numbers."})
                if not 1 <= config["reminderIntervalHours"] <= 48:
                    return self.send_json(400, {"error": "Reminder interval must be between 1 and 48 hours."})
                if not 1 <= config["maxReminders"] <= 10:
                    return self.send_json(400, {"error": "Maximum reminders must be between 1 and 10."})
                if not (0 <= config["quietStartHour"] <= 23 and 1 <= config["quietEndHour"] <= 24 and config["quietStartHour"] < config["quietEndHour"]):
                    return self.send_json(400, {"error": "Set a valid quiet-hours window."})
                for channel in ("sms", "email", "whatsapp"):
                    config["outages"][channel] = bool(config["outages"].get(channel, False))
                state["config"] = config
                save_state(state)
                return self.send_json(200, public_state())
        except ValueError as error:
            return self.send_json(400, {"error": str(error)})

    def create_student(self, data: dict, source: str) -> None:
        for field in ("name", "parentName", "parentEmail", "parentPhone"):
            if not str(data.get(field, "")).strip():
                return self.send_json(400, {"error": f"{field} is required."})
        if not valid_email(data["parentEmail"]):
            return self.send_json(400, {"error": "Enter a valid parent email."})
        if source == "Payment":
            payment_id = str(data.get("paymentId", "")).strip()
            if not payment_id:
                return self.send_json(400, {"error": "Payment reference is required."})
            event_key = f"payment:{payment_id}"
        else:
            event_key = f"trial:{str(data.get('idempotencyKey') or make_id('trial')).strip()}"
        student, duplicate = begin_onboarding(data, source, event_key)
        save_state(state)
        return self.send_json(200 if duplicate else 201, {"student": student, "duplicate": duplicate, "state": public_state()})

    def submit_parent(self, token: str, data: dict) -> None:
        student = student_by_token("parentToken", token)
        if not student or parse_time(student["parentTokenExpiresAt"]) < parse_time(state["virtualNow"]) or student["stage"] != "parent_form":
            return self.send_json(404, {"error": "This onboarding link is invalid, expired, or already completed."})
        email = str(data.get("parentEmail") or student["parentEmail"]).strip()
        phone = str(data.get("parentPhone", ""))
        if not str(data.get("parentName", "")).strip() or not re.fullmatch(r"\+?[0-9 ()-]{8,20}", phone) or not valid_email(email):
            return self.send_json(400, {"error": "Enter a parent name, valid phone number, and email address."})
        student["parentName"] = str(data["parentName"]).strip()
        student["parentPhone"] = phone.strip()
        student["parentEmail"] = email
        student["studentPhone"] = str(data.get("studentPhone", "")).strip()
        student["stage"] = "app_activation"
        student["appToken"] = new_token()
        student["appTokenExpiresAt"] = plus_hours(state["virtualNow"], 168)
        student["stageStartedAt"] = state["virtualNow"]
        student["reminderCount"] = 0
        student["attention"] = False
        student["nextReminderAt"] = plus_hours(state["virtualNow"], state["config"]["reminderIntervalHours"])
        link = app_link(student)
        message = render_template("appLink", student, link=link)
        add_notification(state, student, "Parent form received", "Email", student["cro"], f"{student['name']}'s form is complete", "The parent submitted onboarding details; app download links were sent.")
        add_notification(state, student, "App download link", "SMS", student["parentPhone"], f"Install Alcovia for {student['name']}", message)
        if student["studentPhone"]:
            add_notification(state, student, "App download link", "SMS", student["studentPhone"], "Your Alcovia app is ready", message)
        save_state(state)
        return self.send_json(200, {"ok": True})

    def complete_login(self, token: str) -> None:
        student = student_by_token("appToken", token)
        if not student or parse_time(student["appTokenExpiresAt"]) < parse_time(state["virtualNow"]) or student["stage"] != "app_activation":
            return self.send_json(404, {"error": "This app link is invalid, expired, or already completed."})
        student["stage"] = "active"
        student["stageStartedAt"] = state["virtualNow"]
        student["firstLoginAt"] = state["virtualNow"]
        student["nextReminderAt"] = None
        student["attention"] = False
        notify_parent_and_cro(student, "First login complete", f"{student['name']} is onboarded", render_template("firstLogin", student))
        save_state(state)
        return self.send_json(200, {"ok": True, "studentName": student["name"]})

    def student_action(self, route: str, data: dict) -> None:
        parts = route.strip("/").split("/")
        if len(parts) != 4:
            return self.send_json(404, {"error": "Student action not found."})
        student_id, action = parts[2], parts[3]
        student = next((item for item in state["students"] if item["id"] == student_id), None)
        if not student:
            return self.send_json(404, {"error": "Student not found."})
        if action == "pause":
            student["paused"] = not student.get("paused", False)
            if not student["paused"] and not student.get("attention") and student["stage"] != "active":
                student["nextReminderAt"] = plus_hours(state["virtualNow"], state["config"]["reminderIntervalHours"])
        elif action == "resend":
            if data.get("step") != student["stage"] or student["stage"] == "active":
                return self.send_json(409, {"error": "Only the current incomplete step can be resent."})
            token_prefix = "parent" if student["stage"] == "parent_form" else "app"
            if parse_time(student[f"{token_prefix}TokenExpiresAt"]) <= parse_time(state["virtualNow"]):
                student[f"{token_prefix}Token"] = new_token()
                student[f"{token_prefix}TokenExpiresAt"] = plus_hours(state["virtualNow"], 168)
            if data.get("step") == "parent_form":
                link = parent_link(student)
                notify_parent_and_cro(student, "Manual resend: parent form", f"Complete {student['name']}'s onboarding form", render_template("parentInvite", student, link=link))
            elif data.get("step") == "app_activation":
                link = app_link(student)
                message = render_template("appLink", student, link=link)
                add_notification(state, student, "Manual resend: app download", "SMS", student["parentPhone"], f"Install Alcovia for {student['name']}", message)
                if student.get("studentPhone"):
                    add_notification(state, student, "Manual resend: app download", "SMS", student["studentPhone"], "Your Alcovia app is ready", message)
            else:
                return self.send_json(400, {"error": "Choose a valid onboarding step."})
            student["nextReminderAt"] = None if student["stage"] == "active" else plus_hours(state["virtualNow"], state["config"]["reminderIntervalHours"])
            student["reminderCount"] = 0
            student["attention"] = False
        else:
            return self.send_json(404, {"error": "Unknown student action."})
        save_state(state)
        return self.send_json(200, public_state())

    def retry_notification(self, notification_id: str) -> None:
        item = next((note for note in state["notifications"] if note["id"] == notification_id), None)
        if not item:
            return self.send_json(404, {"error": "Notification not found."})
        if item["status"] != "failed":
            return self.send_json(409, {"error": "Only failed notifications can be retried."})
        student = next((s for s in state["students"] if s["id"] == item["studentId"]), None)
        if not student:
            return self.send_json(404, {"error": "Student not found."})
        delivery = next_allowed_at(state["virtualNow"])
        if parse_time(delivery) > parse_time(state["virtualNow"]):
            item["status"] = "queued"
            item["scheduledAt"] = delivery
            item.pop("retryAt", None)
        else:
            deliver_notification(state, student, item, delivery)
        save_state(state)
        return self.send_json(200, public_state())

    def serve_static(self, route: str) -> None:
        assets = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css"}
        if route not in assets:
            return self.send_json(404, {"error": "Not found."})
        relative = assets[route]
        path = (ROOT / relative).resolve()
        if ROOT not in path.parents or not path.is_file():
            return self.send_json(404, {"error": "Not found."})
        content_type = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}.get(path.suffix, "application/octet-stream")
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def reminder_loop() -> None:
    while True:
        time.sleep(60)
        with LOCK:
            sync_clock()
            save_state(state)


def main() -> None:
    global LIVE_CLOCK
    LIVE_CLOCK = True
    with LOCK:
        if "clockUpdatedAt" not in state:
            state["virtualNow"] = now_iso()
            state["clockUpdatedAt"] = state["virtualNow"]
        sync_clock()
        save_state(state)
    threading.Thread(target=reminder_loop, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Alcovia onboarding engine running at http://localhost:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping Alcovia onboarding engine.", flush=True)
    finally:
        server.server_close()


state = load_state()


if __name__ == "__main__":
    main()
