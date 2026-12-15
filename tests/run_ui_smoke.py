"""Optional JS render smoke test. Requires Node 18+ on PATH or as argv[1]."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory() as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "PORT": str(port), "ALCOVIA_DATA_DIR": data}
    server = subprocess.Popen([sys.executable, "server.py"], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://localhost:{port}"
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Test server exited during startup.")
            try:
                urllib.request.urlopen(base + "/api/state", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Test server did not start.")
        subprocess.run([sys.argv[1] if len(sys.argv) > 1 else "node",
                        "tests/ui_smoke.cjs", base], cwd=ROOT, check=True)
    finally:
        server.terminate()
        server.wait(timeout=10)
