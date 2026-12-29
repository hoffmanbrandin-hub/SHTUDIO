"""Shared test setup: make the app modules importable and provide a fresh CapCut seed project."""
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def drafts(tmp_path):
    """A temporary CapCut drafts folder holding a copy of the small empty seed project (1122)."""
    d = tmp_path / "drafts"
    d.mkdir()
    shutil.copytree(FIXTURES / "capcut_seed", d / "1122")
    return d


@pytest.fixture
def server(tmp_path):
    lib = tmp_path / "lib"
    (lib / "Clip [x]").mkdir(parents=True)
    (lib / "Clip [x]" / "Clip [x].mp4").write_bytes(b"\x00" * 10)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    p = subprocess.Popen([sys.executable, str(ROOT / "studio_app.py"), "-o", str(lib), "--port", str(port), "--no-browser"])
    base = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/api/state")
            break
        except OSError:
            time.sleep(0.1)
    yield base
    p.terminate()


def post(base, path, data):
    req = urllib.request.Request(base + path, json.dumps(data).encode(), {"Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def pytest_collection_modifyitems(config, items):
    """Tests that drive a browser are marked `ui` (slower); `-m "not ui"` runs the quick rest (see run_tests.py)."""
    import inspect
    for item in items:
        fn = getattr(item, "function", None)
        try:
            src = inspect.getsource(fn) if fn else ""
        except (OSError, TypeError):
            src = ""
        if "playwright" in src or "pg." in src or {"browser", "page"} & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.ui)


def pytest_configure(config):
    config.addinivalue_line("markers", "ui: drives a real browser (slower)")
