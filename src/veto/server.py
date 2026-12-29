"""veto serve: keep the model loaded and answer judge requests over a local Unix socket (one JSON object per line).
Hooks start it when it isn't running, and it stops by itself after four hours without work.
If it can't start, the hooks fall back to the rules alone."""
import json
import os
import socketserver
import subprocess
import sys
import time

from .schema import Action

SOCK = os.environ.get("VETO_SOCK", os.path.expanduser("~/.veto/veto.sock"))
SETTLED = 10     # seconds without a changed file before an update counts as finished
FIELDS = set(Action.__dataclass_fields__)


def _code():
    """A mark of the installed code: it changes when Veto is updated. Returns (mark, time of the newest file)."""
    here = os.path.dirname(os.path.abspath(__file__)); seen = []
    for d in (here, os.path.join(here, "hooks")):
        try: seen += [(e.name, s.st_ino, s.st_mtime) for e in os.scandir(d) if e.name.endswith(".py") for s in (e.stat(),)]
        except OSError: pass
    return hash(tuple(sorted(seen))), max((x[2] for x in seen), default=0)


def main(idle: float = 0):
    if up(): print(f"veto is already serving on {SOCK}", flush=True); return 0
    from .model import Model
    from .tune import records
    code = _code()[0]
    model = Model()
    model.judge(Action(tool="bash", command="echo warmup"))
    own, bank = None, os.path.join(model.run, "personal.npz")
    if model.pooled and os.path.exists(bank):
        from .personal import Personal
        own = Personal(bank)

    class H(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                t0 = S.used = time.time()
                try:
                    a = Action(**{k: v for k, v in json.loads(line).items() if k in FIELDS and v is not None})
                    model.trace = [] if own else None
                    v, rec = records(model, a, deep=os.environ.get("VETO_LOOK") != "0")
                    d = v.to_dict(); d["rec"] = rec
                    if own and len(model.trace) == len(rec): d["own"] = own.judge(model.trace, rec)
                    d["ms"] = round((time.time() - t0) * 1000, 1)
                except Exception as e:
                    d = {"error": str(e)[:200]}
                self.wfile.write((json.dumps(d) + "\n").encode()); self.wfile.flush()

    class S(socketserver.UnixStreamServer):
        used = looked = time.time()
        def service_actions(self):
            if idle and time.time() - S.used > idle: self._BaseServer__shutdown_request = True   # nobody has asked for a while: give the memory back
            if idle and time.time() - S.looked > 5:          # Veto was updated and the update is finished: stop, and the next action starts the new version
                S.looked = time.time(); now, newest = _code()
                if now != code and time.time() - newest > SETTLED and time.time() - S.used > 1: self._BaseServer__shutdown_request = True

    os.makedirs(os.path.dirname(SOCK), mode=0o700, exist_ok=True)   # your own folder, so no other user can answer for Veto
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    with S(SOCK, H) as s:
        print(f"veto serving on {SOCK}", flush=True)
        try:
            from . import memory
            if os.path.exists(memory.path()): memory.listing()      # clears command text that versions before 0.7.2 kept
        except Exception: pass
        mine = os.stat(SOCK).st_ino
        s.serve_forever()
        if os.path.exists(SOCK) and os.stat(SOCK).st_ino == mine: os.unlink(SOCK)


def up() -> bool:
    """True when a server answers. A socket file left behind by a crash doesn't count."""
    import socket
    if not os.path.exists(SOCK): return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c: c.settimeout(1); c.connect(SOCK)
        return True
    except OSError: return False


def start(wait: float = 4.0) -> bool:
    """Start the server in the background if it isn't running, and wait for it. One try a minute, so a broken install never slows every action."""
    if up(): return True
    from .setup import model_ready
    if not model_ready(): return False
    home = os.path.dirname(SOCK); os.makedirs(home, mode=0o700, exist_ok=True); lock = SOCK + ".starting"
    try:
        if time.time() - os.path.getmtime(lock) > 60: os.unlink(lock)
    except OSError: pass
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL, 0o600))
        with open(os.path.join(home, "serve.log"), "w") as log:   # its own session, so closing the agent doesn't stop it; its own folder, so no project file is imported
            subprocess.Popen([sys.executable, "-m", "veto.cli", "serve", "--idle", "4"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=home, start_new_session=True)
    except FileExistsError:   # someone else is starting it, or it failed less than a minute ago
        try:
            if time.time() - os.path.getmtime(lock) > wait: return False
        except OSError: pass
    except OSError: return False
    end = time.time() + wait
    while time.time() < end:
        if up():
            try: os.unlink(lock)
            except OSError: pass
            return True
        time.sleep(0.05)
    return False


def ask(action: Action, timeout: float = 1.0, begin: bool = False):
    """Client: returns the server's verdict dict, or None if the server isn't running. `begin` starts it first (the hooks do)."""
    import socket
    if begin and os.environ.get("VETO_START") != "0": start()
    if not os.path.exists(SOCK):
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(timeout); c.connect(SOCK)
            c.sendall((json.dumps({k: getattr(action, k) for k in FIELDS}) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = c.recv(65536)
                if not chunk: break
                buf += chunk
        d = json.loads(buf)
        return None if "error" in d else d
    except Exception:
        return None


if __name__ == "__main__":
    sys.exit(main())
