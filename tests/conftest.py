import os
os.environ["VETO_START"] = "0"   # tests must never start a model in the background of the person running them
# no test may reach the internet or write into the real ~/.veto
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="veto-tests-")
for _k, _f in (("VETO_TUNE", "tune.json"), ("VETO_PERSONAL", "personal.bin"), ("VETO_MEMORY", "memory.json"), ("VETO_JOBS", "jobs.json")): os.environ[_k] = os.path.join(_tmp, _f)


@pytest.fixture(autouse=True)
def no_download(monkeypatch, tmp_path_factory):
    from veto import fetch, job, watch
    mine = os.path.expanduser("~/.veto"); tmp = str(tmp_path_factory.mktemp("veto-home"))
    monkeypatch.setattr(watch, "home", lambda: tmp if os.path.expanduser("~/.veto") == mine else os.path.expanduser("~/.veto"))      # a test with its own HOME keeps it
    def refuse(req, *a, **k):
        url = getattr(req, "full_url", req)
        if "127.0.0.1" in str(url) or "localhost" in str(url) or str(url).startswith("file:"): return real(req, *a, **k)
        raise AssertionError(f"a test tried to download {url}")
    real = fetch.urllib.request.urlopen
    monkeypatch.setattr(fetch.urllib.request, "urlopen", refuse); monkeypatch.setattr(job, "HOME", str(tmp_path_factory.getbasetemp() / "no-request-model"))
