"""After an update, the model process that the hooks started stops by itself, so the next action runs the new code."""
import os
import shutil
import subprocess
import sys
import tempfile
import time

import pytest

SRC = os.path.join(os.path.dirname(__file__), "..", "src", "veto")
FAKE = "THRESH = {'ask_harm': 0.8, 'block': 0.95}\nclass V:\n    def to_dict(self): return {}\nclass Model:\n    pooled=False; run='/nonexistent'; trace=None\n    def judge(self, a): return V()\n"


@pytest.fixture
def copy():
    d = tempfile.mkdtemp(prefix="vr", dir=None if sys.platform == "win32" else "/tmp"); shutil.copytree(SRC, d + "/veto"); open(d + "/veto/model.py", "w").write(FAKE)     # a copy of the package with a model that loads at once
    yield d
    shutil.rmtree(d, ignore_errors=True)


def serve(d, idle):
    p = subprocess.Popen([sys.executable, "-c", f"import veto.server as s; s.SETTLED = 1; s.main({idle})"], cwd=d, env={**os.environ, "PYTHONPATH": d, "VETO_SOCK": d + "/s"}, stdout=subprocess.DEVNULL)
    end = time.time() + 20
    while not os.path.exists(d + "/s") and time.time() < end and p.poll() is None: time.sleep(.05)
    assert os.path.exists(d + "/s"); return p


def test_stops_after_an_update(copy):
    p = serve(copy, 3600)
    try:
        time.sleep(6.5); assert p.poll() is None, "stopped without an update"
        open(copy + "/veto/rules.py", "a").write("\n# updated\n"); p.wait(timeout=15); assert not os.path.exists(copy + "/s")
    finally: p.kill()


def test_your_own_server_keeps_running(copy):
    p = serve(copy, 0)
    try: open(copy + "/veto/rules.py", "a").write("\n# updated\n"); time.sleep(8); assert p.poll() is None
    finally: p.kill()
