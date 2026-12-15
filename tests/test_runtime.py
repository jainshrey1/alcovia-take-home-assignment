"""Exercise the actual server process, demo clock and restart persistence."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RuntimeTest(unittest.TestCase):
    def test_demo_clock_survives_restart(self):
        with tempfile.TemporaryDirectory() as data:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            base = f"http://localhost:{port}"
            env = {**os.environ, "PORT": str(port), "ALCOVIA_DATA_DIR": data}

            def request(path, payload=None):
                body = json.dumps(payload).encode() if payload is not None else None
                req = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=3) as response:
                    return json.load(response)

            def start():
                process = subprocess.Popen([sys.executable, "server.py"], cwd=ROOT, env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("Server exited during startup")
                    try:
                        request("/api/state")
                        return process
                    except OSError:
                        time.sleep(0.1)
                process.terminate()
                process.wait(timeout=10)
                raise RuntimeError("Server did not start")

            process = start()
            try:
                request("/api/clock/prepare-demo", {})
                created = request("/api/payment", {"paymentId": "runtime-1", "name": "Runtime Student",
                    "parentName": "Parent", "parentEmail": "parent@example.com", "parentPhone": "+91 98765 43210"})
                student_id = created["student"]["id"]
                state = request("/api/clock/advance", {"hours": 4})
                student = next(s for s in state["students"] if s["id"] == student_id)
                self.assertEqual(student["reminderCount"], 0)
                state = request("/api/clock/advance", {"hours": 10})
                student = next(s for s in state["students"] if s["id"] == student_id)
                self.assertEqual(student["reminderCount"], 1)
                count = len([n for n in state["notifications"] if n["studentId"] == student_id])
            finally:
                process.terminate()
                process.wait(timeout=10)
            process = start()
            try:
                state = request("/api/state")
                self.assertEqual(len([n for n in state["notifications"] if n["studentId"] == student_id]), count)
                duplicate = request("/api/payment", {"paymentId": "runtime-1", "name": "Runtime Student",
                    "parentName": "Parent", "parentEmail": "parent@example.com", "parentPhone": "+91 98765 43210"})
                self.assertTrue(duplicate["duplicate"])
            finally:
                process.terminate()
                process.wait(timeout=10)
