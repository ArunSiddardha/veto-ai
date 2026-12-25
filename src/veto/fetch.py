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

URL = "https://huggingface.co/ArunSIddu/veto-68m/resolve/main/v0.3/"   # older files stay where they are, so older installs keep working
FILES = {   # name: (bytes, sha256) of release 0.3
    "model.onnx": (273049072, "54ff7623f389e6fdb6bdcd09e586289c1561701eb5dd8425dae864dd6c6231ab"),
    "tokenizer.json": (1774352, "792fc231139dfd493103e271c11441590fac090c7af10ddd893a67026eb447c2"),
    "meta.json": (525, "7b10e78e9ef512665285695d0949fe8845427a18b9c75a0d280be36cb3dfe18b"),
    "personal.npz": (1264812, "5c725c789bcd65b522901a36414f9d19600ad6b2c09960e0949d6b7f07355521"),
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
    while True:
        before = sum(os.path.getsize(os.path.join(home, f)) for f in os.listdir(home) if f.endswith(".part"))
        try:
            for name, (size, want) in files.items(): one(name, size, want, home, url)
            print("Model saved to", home); return 0
        except (OSError, ValueError, urllib.error.URLError) as e:
            now = sum(os.path.getsize(os.path.join(home, f)) for f in os.listdir(home) if f.endswith(".part"))
            left = tries if now > before else left - 1    # a slow line that still makes progress never runs out of tries
            print(f"\nDownload interrupted: {e}. " + ("Carrying on." if left else "Run `veto download` again to carry on from here."), file=sys.stderr)
            if not left: return 1
            time.sleep(min(30, 2 ** (tries - left + 1)))


SOURCE = "veto-ai[model] @ https://github.com/ArunSiddardha/veto-ai/archive/refs/heads/release.tar.gz"   # no git needed


def update(run=subprocess.run) -> int:
    """Only when you ask: install the newest version with pip, then fetch its model files (checked against that version's checksums).
    What Veto learned is in ~/.veto/ and isn't touched."""
    from importlib.metadata import version
    old = version("veto-ai"); py = [sys.executable, "-m"]
    if run(py + ["pip", "install", "--quiet", "--upgrade", SOURCE]).returncode:
        print("The update didn't install, so nothing changed. If you installed Veto with uv or pipx, update it with that tool.", file=sys.stderr); return 1
    new = run(py + ["veto.cli", "--version"], capture_output=True, text=True).stdout.strip() or old     # a fresh process, so the new code answers
    print(f"Veto {old} is already the newest version." if new == old else f"Veto {old} is now {new}. What changed: https://github.com/ArunSiddardha/veto-ai/blob/release/CHANGELOG.md")
    code = run(py + ["veto.cli", "download"]).returncode
    if not code: print("What Veto learned about your work is kept. If `veto serve` is running, restart it.")
    return code
