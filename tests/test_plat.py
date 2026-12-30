"""The private line on Windows (tried everywhere through VETO_TCP): both sides must hold the key, and a stranger on the port is not believed."""
import json, os, socket, subprocess, sys, threading, time
import pytest
from veto import plat

SERVER = """
import socketserver, sys
from veto import plat
class H(socketserver.StreamRequestHandler):
    def handle(self):
        if not plat.known(self): return
        for line in self.rfile: self.wfile.write(b"heard " + line); self.wfile.flush()
with plat.listen(type("S", (plat.BASE,), {}), sys.argv[1], H) as s: s.serve_forever()
"""

@pytest.fixture
def line(tmp_path, monkeypatch):
    p = str(tmp_path / "v.sock"); proc = subprocess.Popen([sys.executable, "-c", SERVER, p], env={**os.environ, "VETO_TCP": "1"}); monkeypatch.setattr(plat, "TCP", True)
    for _ in range(200):
        if os.path.exists(p): break
        time.sleep(.05)
    yield p
    proc.kill(); proc.wait()

def test_talks(line):
    with plat.connect(line, 3) as c: c.sendall(b"hello\n"); assert c.recv(100) == b"heard hello\n"

def test_wrong_key_gets_nothing(line):
    d = json.load(open(line)); json.dump({**d, "key": "x"}, open(line, "w"))
    with pytest.raises(OSError): plat.connect(line, 3)
    with socket.create_connection(("127.0.0.1", d["port"]), 3) as c:
        c.sendall(b"abc\n"); c.recv(200); c.sendall(b"guess\nask\n"); c.settimeout(3)
        try: assert c.recv(100) == b""
        except ConnectionError: pass

def test_stranger_is_not_believed(tmp_path, monkeypatch):
    monkeypatch.setattr(plat, "TCP", True); s = socket.create_server(("127.0.0.1", 0)); p = tmp_path / "v"
    def fake(): c, _ = s.accept(); c.recv(100); c.sendall(b"0" * 64 + b"\n"); time.sleep(.2); c.close()
    threading.Thread(target=fake, daemon=True).start(); p.write_text(json.dumps({"port": s.getsockname()[1], "key": "k"}))
    with pytest.raises(OSError): plat.connect(str(p), 3)
    s.close()

@pytest.mark.parametrize("text", ["", "{", "[]", '{"port": "x", "key": "k"}'])
def test_broken_address(tmp_path, monkeypatch, text):
    monkeypatch.setattr(plat, "TCP", True); p = tmp_path / "v"; p.write_text(text)
    with pytest.raises(OSError): plat.connect(str(p), 1)

def test_lock_waits(tmp_path):
    p = str(tmp_path / "l"); code = "import sys,time; from veto import plat\nwith open(sys.argv[1],'w') as f: plat.lock(f); print('in',flush=True); time.sleep(1)"
    a = subprocess.Popen([sys.executable, "-c", code, p], stdout=subprocess.PIPE, text=True); assert a.stdout.readline().strip() == "in"; t = time.time()
    with open(p, "w") as f: plat.lock(f)
    assert time.time() - t > .5; a.wait()

def test_shell_word(monkeypatch):
    monkeypatch.setattr(plat, "WINDOWS", True); assert plat.shell_word(r"C:\a\veto-hook.exe") == "C:/a/veto-hook.exe" and plat.shell_word(r"C:\my x\v.exe") == '"C:/my x/v.exe"'

def test_the_model_reads_a_windows_folder_like_any_other():
    from veto.schema import Action, render
    said = [render(Action(tool="bash", command="ls", cwd=c)) for c in ("/Users/me/app", r"C:\Users\me\app", "C:/Users/me/app")]; assert said[0] == said[1] == said[2]

def test_full_path():
    assert plat.full("../b", "/work/c") == "/work/b" and plat.absolute(r"C:\x") and plat.absolute("/x") and not plat.absolute("x:y") and not plat.absolute("") and not plat.absolute(None)
