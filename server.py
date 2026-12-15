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
import learning

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ALCOVIA_DATA_DIR", ROOT / "data")).resolve()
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
    "questionTree": learning.DEFAULT_TREE,
    "engagement": {"studyHours": 24, "parentDelayHours": 12, "inactivityHours": 72},
    "templates": {
        "parentInvite": "Hi {{parentName}}, complete {{studentName}}’s secure Alcovia onboarding form: {{link}}",
        "parentReminder": "Reminder {{reminder}}: please complete {{studentName}}’s Alcovia {{step}}: {{link}}",
        "croAssigned": "{{studentName}} has entered onboarding. Parent form link sent to {{parentName}}.",
        "appLink": "{{studentName}} is ready for Alcovia. Install the app and complete first login: {{link}}",
        "firstLogin": "{{studentName}} has installed the app and completed first login.",
        "studyNudge": "Hi {{studentName}}, your study log is due. Please submit it in Alcovia.",
        "parentStudyNudge": "Hi {{parentName}}, please help {{studentName}} submit their study log.",
        "sessionMissed": "{{studentName}} has a missed {{step}} session. Please check the schedule.",
        "inactivity": "{{studentName}} has had no recorded activity. Please follow up with the family.",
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
    loaded["config"]["engagement"] = {**DEFAULT_CONFIG["engagement"], **loaded["config"].get("engagement", {})}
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
    invalid = channel.lower() in ("sms", "whatsapp") and not valid_phone(item["recipient"])
    item["attempts"] += 1
    item["status"] = "failed" if down or invalid else "delivered"
    item["error"] = "Invalid phone number" if invalid else f"{channel} provider is in simulated outage" if down else None
    item.pop("retryAt", None)
    if not down and not invalid:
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
    if not invalid and item["attempts"] < 3 and not item.get("fallbackAttempted"):
        delay = 5 / 60 if item["attempts"] == 1 else 30 / 60
        item["retryAt"] = next_allowed_at(plus_hours(at, delay), store["config"])


def process_outbox(live: bool = False) -> bool:
    changed = False
    now = parse_time(state["virtualNow"])
    for item in list(state["notifications"]):
        due = item.get("scheduledAt") if item["status"] == "queued" else item.get("retryAt") if item["status"] == "failed" else None
        if not due or parse_time(due) > now:
            continue
        student = next((s for s in state["students"] if s["id"] == item["studentId"]), None)
        if not student or student.get("paused"):
            continue
        # A restarted worker sends in the next allowed window, never during quiet hours.
        delivery = next_allowed_at(state["virtualNow"] if live else due, state["config"])
        if parse_time(delivery) > now:
            item["scheduledAt" if item["status"] == "queued" else "retryAt"] = delivery
        else:
            deliver_notification(state, student, item, delivery)
        changed = True
    return changed


def sync_clock() -> None:
    if not LIVE_CLOCK:
        return
    wall = now_iso()
    if state.get("clockMode", "live") == "live":
        state["virtualNow"] = wall
    else:
        previous = state.get("clockUpdatedAt", wall)
        elapsed = max(0, (parse_time(wall) - parse_time(previous)).total_seconds())
        state["virtualNow"] = plus_hours(state["virtualNow"], elapsed / 3600)
    state["clockUpdatedAt"] = wall
    changed = process_reminders(live=True)
    changed = process_engagement() or changed
    changed = process_outbox(live=True) or changed
    if changed:
        save_state(state)


TIMESTAMP_KEYS = {"createdAt", "deliveredAt", "scheduledAt", "retryAt", "stageStartedAt",
                  "parentTokenExpiresAt", "appTokenExpiresAt", "learningTokenExpiresAt",
                  "nextReminderAt", "lastReminderAt", "firstLoginAt", "completedAt",
                  "lastActivityAt", "lastStudyAt", "inactivityAlertAt", "dueAt", "studentAt", "at"}


def record_demo_baseline(cutoff: str | None = None) -> None:
    if state.get("clockMode") == "demo":
        return
    times = set()

    def collect(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in TIMESTAMP_KEYS and isinstance(item, str):
                    if cutoff is None or parse_time(item) <= parse_time(cutoff):
                        times.add(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(state["students"])
    collect(state["notifications"])
    state["clockBaselineTimes"] = sorted(times)
    state["clockMode"] = "demo"


def return_to_live_clock() -> None:
    """Move demo-generated timestamps back while preserving pre-demo history."""
    wall = now_iso()
    offset = parse_time(wall) - parse_time(state["virtualNow"])
    baseline = set(state.get("clockBaselineTimes", []))

    def shift(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in TIMESTAMP_KEYS and isinstance(item, str) and item not in baseline:
                    value[key] = (parse_time(item) + offset).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                else:
                    shift(item)
        elif isinstance(value, list):
            for item in value:
                shift(item)

    if state.get("clockMode") == "demo":
        shift(state["students"])
        shift(state["notifications"])
    state["virtualNow"] = wall
    state["clockUpdatedAt"] = wall
    state["clockMode"] = "live"
    state.pop("clockBaselineTimes", None)


def notify_parent_and_cro(student: dict, kind: str, subject: str, body: str, at: str | None = None) -> None:
    # When both parent channels are already scheduled, retry each independently.
    # Falling back between them would deliver the same message twice.
    paired = bool(student.get("parentEmail"))
    add_notification(state, student, kind, "SMS", student["parentPhone"], subject, body, at, allow_fallback=not paired)
    if student.get("parentEmail"):
        add_notification(state, student, kind, "Email", student["parentEmail"], subject, body, at, allow_fallback=False)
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
    add_notification(state, student, "Parent onboarding link", "SMS", student["parentPhone"], f"Complete {student['name']}'s onboarding form", message, allow_fallback=False)
    add_notification(state, student, "Parent onboarding link", "Email", student["parentEmail"], f"Complete {student['name']}'s onboarding form", f"This secure link expires in 7 days. {message}", allow_fallback=False)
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


def start_learning(student: dict) -> None:
    if not student.get("learning"):
        student["learning"] = {
            "tree": json.loads(json.dumps(state["config"]["questionTree"])),
            "answers": {}, "completedAt": None,
        }
    if not student.get("learningToken") or parse_time(student["learningTokenExpiresAt"]) <= parse_time(state["virtualNow"]):
        student["learningToken"] = new_token()
        student["learningTokenExpiresAt"] = plus_hours(state["virtualNow"], 168)


def start_engagement(student: dict) -> None:
    if not student.get("engagement"):
        now = state["virtualNow"]
        student["engagement"] = {"lastActivityAt": now, "lastStudyAt": now, "sessions": [],
                                "studyCycle": None, "inactivityAlertAt": None, "history": []}


def cancel_engagement_notices(student: dict, kinds: tuple) -> None:
    for note in state["notifications"]:
        if note["studentId"] == student["id"] and any(note["type"] in (kind, kind + " (fallback)") for kind in kinds) and note["status"] in ("queued", "failed"):
            note["status"] = "cancelled"
            note["error"] = "Activity completed before delivery."
            note.pop("retryAt", None)


def record_activity(student: dict, event: str) -> None:
    e = student["engagement"]
    now = state["virtualNow"]
    e["lastActivityAt"] = now
    e["inactivityAlertAt"] = None
    cancel_engagement_notices(student, ("Inactivity escalation (CRO)",))
    if event == "study":
        e["lastStudyAt"] = now
        e["studyCycle"] = None
        cancel_engagement_notices(student, ("Study log due", "Study log overdue (parent)"))
    e["history"].append({"at": now, "event": "Study log submitted" if event == "study" else "Activity recorded"})


def engagement_notice(student: dict, kind: str, recipient: str, template: str, **extra) -> dict:
    body = render_template(template, student, **extra)
    return add_notification(state, student, kind, "SMS" if recipient != "cro" else "Email",
                            student.get("studentPhone", "") if recipient == "student" else
                            student["parentPhone"] if recipient == "parent" else student["cro"],
                            kind, body)


def notify_engagement(student: dict, kind: str, template: str, recipients: tuple, **extra) -> None:
    for recipient in recipients:
        if recipient == "student" and not student.get("studentPhone"):
            recipient = "parent"
        engagement_notice(student, kind, recipient, template, **extra)


def process_engagement() -> bool:
    changed = False
    now = state["virtualNow"]
    config = state["config"]["engagement"]
    for student in state["students"]:
        e = student.get("engagement")
        if not e or student.get("paused") or student["stage"] != "active":
            continue
        cycle = e.get("studyCycle")
        if not cycle and parse_time(plus_hours(e["lastStudyAt"], config["studyHours"])) <= parse_time(now):
            recipient = "student" if student.get("studentPhone") else "parent"
            note = engagement_notice(student, "Study log due", recipient, "studyNudge" if recipient == "student" else "parentStudyNudge")
            e["studyCycle"] = {"studentAt": note["scheduledAt"], "parentSent": recipient == "parent"}
            cycle = e["studyCycle"]
            e["history"].append({"at": now, "event": "Study log nudge"})
            changed = True
        if cycle and not cycle["parentSent"] and parse_time(plus_hours(cycle["studentAt"], config["parentDelayHours"])) <= parse_time(now):
            engagement_notice(student, "Study log overdue (parent)", "parent", "parentStudyNudge")
            cycle["parentSent"] = True
            e["history"].append({"at": now, "event": "Parent study log nudge"})
            changed = True
        for session in e["sessions"]:
            if session["status"] == "pending" and parse_time(session["dueAt"]) <= parse_time(now):
                session["status"] = "missed"
                recipients = ("student", "parent", "cro") if student.get("studentPhone") else ("parent", "cro")
                for recipient in recipients:
                    note = engagement_notice(student, "Missed session", recipient, "sessionMissed", step=session["type"])
                    note["sessionId"] = session["id"]
                e["history"].append({"at": now, "event": f"Missed {session['type']} session"})
                changed = True
        alert_anchor = e.get("inactivityAlertAt") or e["lastActivityAt"]
        if parse_time(plus_hours(alert_anchor, config["inactivityHours"])) <= parse_time(now):
            engagement_notice(student, "Inactivity escalation (CRO)", "cro", "inactivity")
            e["inactivityAlertAt"] = now
            e["history"].append({"at": now, "event": "Inactivity escalated to CRO"})
            changed = True
    return changed


def public_state() -> dict:
    students = []
    for student in state["students"]:
        safe = {key: value for key, value in student.items() if key not in {"parentToken", "appToken", "learningToken", "learning"}}
        safe["parentLink"] = parent_link(student)
        safe["appLink"] = app_link(student)
        if student.get("learningToken"):
            safe["learningLink"] = f"http://localhost:{PORT}/?learn={student['learningToken']}"
            safe["learningComplete"] = bool(student.get("learning", {}).get("completedAt"))
        students.append(safe)
    return {"config": state["config"], "students": students, "notifications": state["notifications"],
            "virtualNow": state["virtualNow"], "clockMode": state.get("clockMode", "live")}


def student_by_token(field: str, token: str) -> dict | None:
    if not token:
        return None
    return next((student for student in state["students"] if secrets.compare_digest(str(student.get(field, "")), str(token or ""))), None)


def valid_email(value: object) -> bool:
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", str(value or "")))


def valid_phone(value: object) -> bool:
    text = str(value or "").strip()
    return bool(re.fullmatch(r"\+?[0-9 ()-]+", text) and 8 <= len(re.sub(r"\D", "", text)) <= 15)


class Handler(BaseHTTPRequestHandler):
    server_version = "AlcoviaDemo/1.0"

    def log_message(self, _format: str, *args: object) -> None:
        # Tokens appear in portal API paths; never write them to logs.
        route = urlsplit(self.path).path
        if route.startswith(("/api/parent/", "/api/activate/", "/api/learn/")):
            route = "/".join(route.split("/")[:3]) + "/[redacted]"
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
            if route.startswith("/api/learn/"):
                return self.learning_request(route.split("/")[3])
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
                    record_demo_baseline()
                    state["virtualNow"] = plus_hours(state["virtualNow"], hours)
                    process_reminders()
                    process_engagement()
                    process_outbox()
                    save_state(state)
                    return self.send_json(200, public_state())
                if route == "/api/clock/prepare-demo":
                    record_demo_baseline()
                    local = parse_time(state["virtualNow"]).astimezone(IST)
                    target = local.replace(hour=18, minute=0, second=0, microsecond=0)
                    if target <= local:
                        target += timedelta(days=1)
                    state["virtualNow"] = target.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    process_reminders()
                    process_engagement()
                    process_outbox()
                    save_state(state)
                    return self.send_json(200, public_state())
                if route == "/api/clock/live":
                    return_to_live_clock()
                    save_state(state)
                    return self.send_json(200, public_state())
                if route == "/api/config":
                    return self.send_json(405, {"error": "Use PUT to update settings."})
                if route.startswith("/api/parent/"):
                    return self.submit_parent(route.rsplit("/", 1)[-1], data)
                if route.startswith("/api/activate/"):
                    return self.complete_login(route.rsplit("/", 1)[-1])
                if route.startswith("/api/learn/"):
                    parts = route.strip("/").split("/")
                    return self.learning_request(parts[2], data, activity=len(parts) == 4 and parts[3] == "activity")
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
                config["engagement"] = {**state["config"]["engagement"], **(data.get("engagement") or {})}
                try:
                    learning.validate_tree(config["questionTree"])
                    for key in ("studyHours", "parentDelayHours", "inactivityHours"):
                        config["engagement"][key] = int(config["engagement"][key])
                        if not 1 <= config["engagement"][key] <= 720:
                            raise ValueError("Engagement thresholds must be between 1 and 720 hours.")
                except (TypeError, ValueError) as error:
                    return self.send_json(400, {"error": str(error)})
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
        if not valid_phone(data["parentPhone"]) or (data.get("studentPhone") and not valid_phone(data["studentPhone"])):
            return self.send_json(400, {"error": "Enter valid phone numbers with 8–15 digits."})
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
        if not str(data.get("parentName", "")).strip() or not valid_phone(phone) or not valid_email(email) or (data.get("studentPhone") and not valid_phone(data["studentPhone"])):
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
        start_learning(student)
        notify_parent_and_cro(student, "First login complete", f"{student['name']} is onboarded", render_template("firstLogin", student))
        save_state(state)
        return self.send_json(200, {"ok": True, "studentName": student["name"], "learningLink": f"/?learn={student['learningToken']}"})

    def learning_request(self, token: str, data: dict | None = None, activity: bool = False) -> None:
        student = student_by_token("learningToken", token)
        if not student or student["stage"] != "active" or parse_time(student["learningTokenExpiresAt"]) <= parse_time(state["virtualNow"]):
            return self.send_json(404, {"error": "This learning link is invalid or expired. Ask your CRO for a new link."})
        session = student["learning"]
        if data is not None:
            if activity:
                if not session["completedAt"]:
                    return self.send_json(409, {"error": "Complete onboarding questions first."})
                if data.get("event") not in ("study", "activity"):
                    return self.send_json(400, {"error": "Choose study or activity."})
                record_activity(student, data["event"])
            else:
                try:
                    question = learning.answer_question(session, data.get("questionId"), data.get("answer"))
                except ValueError as error:
                    return self.send_json(409, {"error": str(error)})
                if question is None:
                    session["completedAt"] = state["virtualNow"]
                    start_engagement(student)
            save_state(state)
        question = learning.next_question(session["tree"], session["answers"])
        return self.send_json(200, {"studentName": student["name"], "question": question,
                                   "completed": bool(session["completedAt"]), "answers": session["answers"]})

    def student_action(self, route: str, data: dict) -> None:
        parts = route.strip("/").split("/")
        if len(parts) != 4:
            return self.send_json(404, {"error": "Student action not found."})
        student_id, action = parts[2], parts[3]
        student = next((item for item in state["students"] if item["id"] == student_id), None)
        if not student:
            return self.send_json(404, {"error": "Student not found."})
        if action == "learning":
            if student["stage"] != "active":
                return self.send_json(409, {"error": "First login must be completed first."})
            start_learning(student)
        elif action == "engagement":
            if not student.get("engagement"):
                return self.send_json(409, {"error": "Complete adaptive onboarding first."})
            event = data.get("event")
            if event in ("study", "activity"):
                record_activity(student, event)
            elif event == "session_add":
                kind = data.get("type")
                try:
                    hours = float(data.get("hours", 0))
                except (TypeError, ValueError):
                    hours = 0
                if kind not in ("class", "mentor") or not 0 < hours <= 720:
                    return self.send_json(400, {"error": "Choose class or mentor and a due time within 720 hours."})
                student["engagement"]["sessions"].append({"id": make_id("session"), "type": kind,
                    "dueAt": plus_hours(state["virtualNow"], hours), "status": "pending"})
            elif event == "session_complete":
                session = next((s for s in student["engagement"]["sessions"] if s["id"] == data.get("sessionId")), None)
                if not session or session["status"] == "completed":
                    return self.send_json(409, {"error": "Session is missing or already completed."})
                session["status"] = "completed"
                related = {n["id"] for n in state["notifications"] if n.get("sessionId") == session["id"]}
                for note in state["notifications"]:
                    if (note.get("sessionId") == session["id"] or note.get("fallbackFor") in related) and note["status"] in ("queued", "failed"):
                        note["status"] = "cancelled"
                        note["error"] = "Session completed before delivery."
                        note.pop("retryAt", None)
                record_activity(student, "activity")
            else:
                return self.send_json(400, {"error": "Unknown engagement event."})
        elif action == "pause":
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
        assets = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/operations.js": "operations.js", "/styles.css": "styles.css"}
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
        if "clockMode" not in state:
            previous = state.get("clockUpdatedAt", state["virtualNow"])
            offset = abs((parse_time(state["virtualNow"]) - parse_time(previous)).total_seconds())
            if offset > 5 and state["students"]:
                record_demo_baseline(cutoff=previous)
            else:
                state["clockMode"] = "live"
        # Old empty demo stores can return to wall time without changing any records.
        if not state["students"] and not state["notifications"]:
            state["clockMode"] = "live"
        if state["clockMode"] == "live":
            state["virtualNow"] = now_iso()
            state["clockUpdatedAt"] = state["virtualNow"]
        elif "clockUpdatedAt" not in state:
            state["clockUpdatedAt"] = now_iso()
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
