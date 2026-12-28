"""`veto download`: fetch the released model into ~/.veto/model. Standard library, plus certifi's certificates.
A dropped connection keeps what has arrived in a .part file, and the next try carries on from there. Every file must match its checksum."""
from __future__ import annotations

import hashlib
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = "https://huggingface.co/ArunSIddu/veto-68m/resolve/main/v0.6/"   # older files stay where they are, so older installs keep working
FILES = {   # name: (bytes, sha256) of release 0.6
    "model.onnx": (273049072, "368525c68d83c8f6f94df8e3e883abf4cca9a247156d15e6e1dd14802d02c2da"),
    "tokenizer.json": (1774352, "792fc231139dfd493103e271c11441590fac090c7af10ddd893a67026eb447c2"),
    "meta.json": (529, "df30febd2efd70f451b7eabcd276e7e058ae5d07bf0374d0257637b37bd3e029"),
    "personal.npz": (1264812, "61dab9e1c7ba111c809801e8375b63a86d133a273b16528e3eb259f8a0941f3e"),
}

JOB_URL = "https://huggingface.co/ArunSIddu/veto-68m/resolve/main/v0.7-job/"
JOB_FILES = {   # the optional request model (veto.job), only for people who ask for it
    "model.onnx": (273024069, "25ce65c8cb0c0a1ea379a399e51d321a8613cf07d45678e693a18d7450657510"),
    "tokenizer.json": (1774352, "bd629cd28d31d67ce503f5effeca7c7d8edc3afc86243b250c00eafc4cb6ff79"),
    "meta.json": (118, "0231c700e4c928bdb37e710ea8cd44b6919d2eba429c7b51b70810d44d3bc008"),
}


def tls():
    """The system's certificates plus certifi's, because some Python installs on macOS come with none."""
    c = ssl.create_default_context()
    try:
        import certifi
        c.load_verify_locations(certifi.where())
    except ImportError:
        pass
    return c


def sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def one(name: str, size: int, want: str, home: str, url: str) -> None:
    """Bring one file up to date, or raise. Leaves a .part file behind when the connection drops."""
    dst, part = os.path.join(home, name), os.path.join(home, name + ".part")
    if os.path.exists(dst) and os.path.getsize(dst) == size and sha(dst) == want:
        return
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > size: have = 0
    if have < size:
        req = urllib.request.Request(url + name, headers={"User-Agent": "veto-ai", **({"Range": f"bytes={have}-"} if have else {})})
        with urllib.request.urlopen(req, timeout=30, context=tls()) as r:
            if have and r.status != 206: have = 0        # the server sent the whole file again
            with open(part, "ab" if have else "wb") as f:
                shown = -1
                while b := r.read1(1 << 18):
                    f.write(b); have += len(b); pct = 100 * have // size
                    if size > 10_000_000 and pct != shown and sys.stderr.isatty():
                        shown = pct; print(f"\r{name}: {pct}% of {size / 1e6:.0f} MB", end="", file=sys.stderr, flush=True)
        if have < size: raise ConnectionError(f"the connection closed at {have / 1e6:.0f} of {size / 1e6:.0f} MB")
    if sha(part) != want:
        os.remove(part); raise ValueError(f"{name} doesn't match its checksum, so it was thrown away")
    os.replace(part, dst)


def download(home: str, tries: int = 8, url: str = URL, files: dict = FILES) -> int:
    os.makedirs(home, exist_ok=True); left = tries
    mark = lambda: [os.stat(p).st_mtime_ns if os.path.exists(p) else 0 for p in (os.path.join(home, f) for f in files)]
    was = mark()
    while True:
        before = sum(os.path.getsize(os.path.join(home, f)) for f in os.listdir(home) if f.endswith(".part"))
        try:
            for name, (size, want) in files.items(): one(name, size, want, home, url)
            print("Model saved to", home)
            if any(was) and mark() != was: switched(home)
            return 0
        except (OSError, ValueError, urllib.error.URLError) as e:
            now = sum(os.path.getsize(os.path.join(home, f)) for f in os.listdir(home) if f.endswith(".part"))
            left = tries if now > before else left - 1    # a slow line that still makes progress never runs out of tries
            print(f"\nDownload interrupted: {e}. " + ("Carrying on." if left else "Run `veto download` again to carry on from here."), file=sys.stderr)
            if not left: return 1
            time.sleep(min(30, 2 ** (tries - left + 1)))


def switched(home: str) -> None:
    """A newer model has replaced an older one. Let the next action start it: a process that is still running holds the old model, and without
    its socket file nobody asks it any more, so it stops by itself later. Memories made by another model can't be used by this one; say so."""
    from . import personal, server
    if os.path.exists(server.SOCK): os.unlink(server.SOCK)
    print("The next action uses the new model.")
    try: learned, new = personal.count(), personal.Personal(os.path.join(home, "personal.npz")).space
    except Exception: return
    if learned and personal.space() != new:
        print("Continuous learning starts again, because what Veto learned belongs to the old model. It needs 300 actions. Your settings, company rules and approvals stay.")


SOURCE = "veto-ai[model] @ https://github.com/ArunSiddardha/veto-ai/archive/refs/heads/release.tar.gz"   # no git needed


def update(run=subprocess.run) -> int:
    """Only when you ask: install the newest version with pip, then fetch its model files (checked against that version's checksums).
    Your settings and rules are in ~/.veto/ and aren't touched."""
    from importlib.metadata import version
    old = version("veto-ai"); py = [sys.executable, "-m"]
    if run(py + ["pip", "install", "--quiet", "--upgrade", SOURCE]).returncode:
        print("The update didn't install, so nothing changed. If you installed Veto with uv or pipx, update it with that tool.", file=sys.stderr); return 1
    new = run(py + ["veto.cli", "--version"], capture_output=True, text=True).stdout.strip() or old     # a fresh process, so the new code answers
    print(f"Veto {old} is already the newest version." if new == old else f"Veto {old} is now {new}. What changed: https://github.com/ArunSiddardha/veto-ai/blob/release/CHANGELOG.md")
    from .job import HOME as JOB
    code = run(py + ["veto.cli", "download"]).returncode or (run(py + ["veto.cli", "download", "--jobs"]).returncode if os.path.isdir(JOB) else 0)
    if not code: print("Your settings and company rules are kept. The running model switches to the new version by itself within a minute; if you started `veto serve` yourself, restart it.")
    return code
