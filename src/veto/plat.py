"""What differs between Windows and the rest: locking a file, and the private line between the hook and the model process.

macOS and Linux use a Unix socket in your own folder. Windows has none in Python, so there it is a port on this computer only. Any program can open such a port,
so a random key in your own folder proves both sides to each other: a stranger can neither ask Veto nor answer for it."""
from __future__ import annotations
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"
TCP = WINDOWS or os.environ.get("VETO_TCP") == "1"


def lock(f) -> None:
    """Wait for this file alone; let go when it is closed."""
    if not WINDOWS:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX); return
    import msvcrt
    end = time.time() + 20
    while True:
        try: f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1); return
        except OSError:
            if time.time() > end: raise
            time.sleep(0.02)


def _proof(key: str, who: str, nonce: str) -> bytes: return hmac.new(key.encode(), f"{who}:{nonce}".encode(), hashlib.sha256).hexdigest().encode()


def _line(c) -> bytes:
    b = b""
    while not b.endswith(b"\n") and len(b) < 200:
        x = c.recv(1)
        if not x: break
        b += x
    return b.strip()


def connect(path: str, timeout: float):
    """A line to the running model, or OSError."""
    if not TCP:
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.settimeout(timeout)
        try: c.connect(path)
        except OSError: c.close(); raise
        return c
    try: d = json.load(open(path, encoding="utf-8")); port, key = int(d["port"]), str(d["key"])
    except (ValueError, KeyError, TypeError) as e: raise OSError("no address for the model") from e
    c = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        nonce = secrets.token_hex(16); c.sendall(nonce.encode() + b"\n")
        if not hmac.compare_digest(_line(c), _proof(key, "veto", nonce)): raise OSError("something else answers on Veto's port")
        c.sendall(_proof(key, "hook", nonce) + b"\n"); return c
    except BaseException: c.close(); raise


def known(handler) -> bool:
    """On the server's side: does the caller hold the key?"""
    key = getattr(handler.server, "key", None)
    if key is None: return True
    handler.connection.settimeout(5)
    try:
        nonce = handler.rfile.readline(200).strip().decode("ascii"); handler.wfile.write(_proof(key, "veto", nonce) + b"\n"); handler.wfile.flush()
        ok = hmac.compare_digest(handler.rfile.readline(200).strip(), _proof(key, "hook", nonce))
    except (OSError, ValueError): return False
    handler.connection.settimeout(None); return ok


BASE = socketserver.TCPServer if TCP else socketserver.UnixStreamServer


def listen(cls, path: str, handler):
    """The server, with its address written where the hook looks for it."""
    if not TCP: return cls(path, handler)
    s = cls(("127.0.0.1", 0), handler); s.key = secrets.token_hex(32); tmp = f"{path}.{os.getpid()}"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f: json.dump({"port": s.server_address[1], "key": s.key}, f)
    os.replace(tmp, path); return s


def detached() -> dict:
    """How to start a process that outlives the agent."""
    if not WINDOWS: return {"start_new_session": True}
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}


def utf8() -> None:
    """Windows reads and writes in an old alphabet by default; Claude Code speaks UTF-8."""
    for s in (sys.stdin, sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError): pass


def shell_word(p: str) -> str:
    """A program's path as Git Bash, cmd and PowerShell all read it."""
    import shlex
    if not WINDOWS: return shlex.quote(p)
    p = p.replace("\\", "/"); return f'"{p}"' if " " in p else p


ADMIN = "C:/Program Files/Veto" if WINDOWS else "/etc/veto"      # a folder only an administrator can write to


def absolute(p: str | None) -> bool:
    return bool(p) and (p.startswith("/") or bool(re.match(r"[A-Za-z]:[\\/]", p)))


def slashes(p: str) -> str: return p.replace("\\", "/") if WINDOWS else p


def native(p: str) -> str:
    """Git Bash writes C:/work as /c/work; Python on Windows only knows the first."""
    return re.sub(r"^/([A-Za-z])(?=/|$)", lambda m: m[1].upper() + ":", slashes(p)) if WINDOWS else p


def full(p: str, cwd: str | None) -> str:
    """The whole path, always with forward slashes."""
    return slashes(os.path.normpath(os.path.join(native(cwd or ""), os.path.expanduser(native(p)))))
