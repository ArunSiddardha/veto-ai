"""`veto download` against a local server that drops connections, ignores ranges or sends a wrong file."""
import hashlib
import http.server
import os
import threading
import pytest
from veto import fetch

DATA = os.urandom(900_000)
FILES = {"m.bin": (len(DATA), hashlib.sha256(DATA).hexdigest())}


@pytest.fixture
def server(monkeypatch):
    st = {"cut": None, "ranges": True, "body": DATA, "seen": []}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            r = self.headers.get("Range"); st["seen"].append(r); a = int(r[6:-1]) if r and st["ranges"] else 0
            body = st["body"][a:]; self.send_response(206 if a else 200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body[:st["cut"]] if st["cut"] else body)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(fetch.time, "sleep", lambda t: None); st["url"] = f"http://127.0.0.1:{s.server_port}/"
    yield st
    s.shutdown()


def get(st, home, **kw): return fetch.download(str(home), url=st["url"], files=FILES, **kw)


def test_plain_download_then_nothing_to_do(server, tmp_path):
    assert get(server, tmp_path) == 0 and (tmp_path / "m.bin").read_bytes() == DATA
    assert get(server, tmp_path) == 0 and len(server["seen"]) == 1


def test_carries_on_after_every_drop(server, tmp_path):
    server["cut"] = 100_000                          # nine pieces, more drops than tries
    assert get(server, tmp_path, tries=2) == 0 and (tmp_path / "m.bin").read_bytes() == DATA
    assert server["seen"][:3] == [None, "bytes=100000-", "bytes=200000-"]


def test_server_without_ranges_starts_over_cleanly(server, tmp_path):
    (tmp_path / "m.bin.part").write_bytes(b"x" * 5000); server["ranges"] = False
    assert get(server, tmp_path) == 0 and (tmp_path / "m.bin").read_bytes() == DATA


def test_wrong_file_is_never_installed(server, tmp_path, capsys):
    server["body"] = b"y" * len(DATA)
    assert get(server, tmp_path, tries=2) == 1 and not (tmp_path / "m.bin").exists() and "checksum" in capsys.readouterr().err


def test_no_network_ends_with_a_plain_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch.time, "sleep", lambda t: None)
    assert fetch.download(str(tmp_path), tries=2, url="http://127.0.0.1:9/", files=FILES) == 1
    assert "carry on from here" in capsys.readouterr().err


def test_update_runs_pip_then_the_new_download(capsys):
    from types import SimpleNamespace as R
    from veto import fetch
    seen = []
    def run(c, **k): seen.append(c[2:]); return R(returncode=0, stdout="9.9.9\n")
    assert fetch.update(run) == 0 and seen[0][:2] == ["pip", "install"] and seen[-1] == ["veto.cli", "download"] and "9.9.9" in capsys.readouterr().out


def test_failed_update_stops_before_the_download():
    from types import SimpleNamespace as R
    from veto import fetch
    seen = []
    def run(c, **k): seen.append(c[2:]); return R(returncode=1, stdout="")
    assert fetch.update(run) == 1 and len(seen) == 1


def test_a_new_model_is_used_by_the_next_action(server, tmp_path, monkeypatch, capsys):
    """A running process keeps the old model loaded, so its socket is taken away; a first download or an unchanged one touches nothing."""
    from veto import server as srv
    home = tmp_path / "model"; home.mkdir(); sock = tmp_path / "s"; sock.write_text(""); monkeypatch.setattr(srv, "SOCK", str(sock))
    assert get(server, home) == 0 and sock.exists()                       # first download: nothing was running on an older model
    assert get(server, home) == 0 and sock.exists()                       # nothing changed
    (home / "m.bin").write_bytes(b"old model")
    assert get(server, home) == 0 and not sock.exists() and "next action uses the new model" in capsys.readouterr().out


def test_says_when_learning_starts_again(tmp_path, monkeypatch, capsys):
    np = pytest.importorskip("numpy")
    from veto import personal, server as srv
    monkeypatch.setattr(srv, "SOCK", str(tmp_path / "none")); p = tmp_path / "p.bin"; monkeypatch.setenv("VETO_PERSONAL", str(p))
    np.savez(tmp_path / "personal.npz", mu=np.zeros(personal.DIM), sd=np.ones(personal.DIM), V=np.eye(personal.DIM), s=np.ones(personal.DIM), H=np.eye(personal.DIM)[:2])
    fetch.switched(str(tmp_path)); assert "starts again" not in capsys.readouterr().out          # nothing had been learned
    p.write_bytes(b"\0" * personal.SIZE); (tmp_path / "p.bin.space").write_text("another")
    fetch.switched(str(tmp_path)); assert "starts again" in capsys.readouterr().out
    (tmp_path / "p.bin.space").write_text(personal.Personal(str(tmp_path / "personal.npz")).space)
    fetch.switched(str(tmp_path)); assert "starts again" not in capsys.readouterr().out          # same memory model: kept


def test_the_model_never_shows_a_percentage():
    from veto.model import said
    assert not any(ch.isdigit() or ch == "%" for ph in (0.0, 0.3, 0.6, 0.97) for top in ("safe", "exfiltration", "risky_reversible") for ch in said(ph, top))
    assert "somewhat" in said(0.6, "exfiltration") and said(0.1, "safe") == "model: looks ordinary"
