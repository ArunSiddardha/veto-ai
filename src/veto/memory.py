"""Veto's memory of your answers. After you approve the same question a few times in one project, Veto stops asking it.

What it can and cannot do:
  - It can only turn an "ask" into "run". A block never reaches it, and neither do questions about production, code fetched from the network,
    or actions that follow text the agent read.
  - It learns the exact command in the exact folder. If a script or build file named in it changes, the approval no longer matches.
  - It counts an approval only when Veto asked, the session shows prompts to a person, and the action then ran.
  - Commands whose meaning can change (variables, wildcards, cd, python -m, scripts it cannot find) are never learned.
  - Approvals expire after 30 days. Everything stays in one local file: `veto memory list`, `forget`, `clear`.
Limit: an agent that can write any file you can write could edit that file. The hook blocks actions that name it, which stops plain attempts only."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import time

from . import plat
from .schema import Action, Verdict

NEED, DAYS, MAX_BYTES = 3, 30, 5_000_000
PROMPTS = ("default", "acceptEdits")  # modes where an "ask" is answered by a person
NEVER = {"db_ask", "unread_ask", "env_prod", "remote_code", "obfuscated", "credential_misuse", "scope_mismatch", "privileged", "persistence"}
BUILD = {"make": ("Makefile", "makefile", "GNUmakefile"), "just": ("justfile", "Justfile"), "npm": ("package.json",), "yarn": ("package.json",),
         "pnpm": ("package.json",), "bun": ("package.json",), "docker": ("Dockerfile", "docker-compose.yml", "compose.yaml", "compose.yml")}
INTERPRETERS = re.compile(r"(?:ba|z|da|k)?sh|python[\d.]*|node|ruby|perl|php|deno|osascript")
SKIP = {"cd", "pushd", "popd", "eval", "source", ".", "exec", "xargs", "env", "ssh", "sudo", "doas", "su", "npx", "uvx", "pipx", "alias", "export"}


def path() -> str:
    return os.environ.get("VETO_MEMORY", os.path.expanduser("~/.veto/memory.json"))


def on() -> bool:
    return os.environ.get("VETO_LEARN") == "1"


def touches_memory(a: Action) -> bool:
    """True when an action names Veto's own memory. The agent must not teach its own guard."""
    text = " ".join(str(x) for x in (a.command, a.file, json.dumps(a.args) if a.args else "") if x).replace("'", "").replace('"', "").replace("\\", "")
    text += " " + " ".join(str(x) for x in (a.command, a.file) if x and "\\" in str(x)).replace("\\", "/")
    if a.tool in ("edit", "write"):
        return os.path.realpath(os.path.expanduser(a.file or "")) == os.path.realpath(path()) or "/.veto/" in (a.file or "").replace("\\", "/")
    from . import personal, tune
    return bool(re.search(r"\.veto\b|VETO_(MEMORY|LEARN|TUNE|PERSONAL|JOB)|veto\.(memory|tune|personal)|\bPostToolUse\b.*veto", text)) or path() in text or tune.path() in text or personal.path() in text


def _digest(p: str):
    try:
        if not os.path.isfile(p) or os.path.getsize(p) > MAX_BYTES:
            return None
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def key(a: Action):
    """Identity of this exact action in this exact place, or None when it is not something Veto may learn."""
    if a.tool != "bash" or not a.command or not a.cwd or a.untrusted or re.search(r"[$`*?\[{\n~]|<<|<\(|>\(", a.command):
        return None
    try:
        lx = shlex.shlex(a.command, posix=True, punctuation_chars=True); lx.whitespace_split = True; lx.commenters = ""; words = list(lx)
    except ValueError:
        return None
    cwd, files, start = os.path.realpath(a.cwd), {}, True
    for i, w in enumerate(words):
        if w and set(w) <= set("();<>|&"):
            start = start or not set(w) <= set("<>") ; continue
        p = os.path.join(cwd, w)
        d = _digest(p)
        if d:
            files[w] = d
        elif os.path.isfile(p):
            return None  # too large or unreadable: cannot notice a change
        if start:
            name = os.path.basename(w)
            if name in SKIP or "=" in w:
                return None
            if "/" in w and not d:
                return None  # a script we cannot read
            if INTERPRETERS.fullmatch(name):
                nxt = words[i + 1] if i + 1 < len(words) else ""
                if not _digest(os.path.join(cwd, nxt)):
                    return None  # only "python known_file.py" style calls
            for b in BUILD.get(name, ()):
                if _digest(os.path.join(cwd, b)):
                    files[b] = _digest(os.path.join(cwd, b))
            if name in BUILD and any(o in words for o in ("-C", "-f", "--prefix", "--file", "--directory", "--cwd", "--dir")):
                return None
            start = False
    return hashlib.sha256(json.dumps([a.tool, a.command, cwd, sorted(files.items())]).encode()).hexdigest()[:32]


@contextlib.contextmanager
def _store(write: bool):
    p = path(); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(p + ".lock", "w", encoding="utf-8") as lock:
        plat.lock(lock)
        try:
            with open(p, encoding="utf-8") as f: d = json.load(f)
            if not isinstance(d.get("learned"), dict) or not isinstance(d.get("pending"), dict): raise ValueError
        except (OSError, ValueError, AttributeError):
            d = {"learned": {}, "pending": {}}
        old = [r for part in d.values() if isinstance(part, dict) for r in part.values() if isinstance(r, dict) and "show" in r and not LABEL.fullmatch(str(r["show"]))]
        for r in old: r["show"] = ""      # until 0.7.1 this held the first 160 characters of the command, passwords masked
        write = write or bool(old)
        yield d
        if write:
            fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
            os.replace(p + ".tmp", p)


LABEL = re.compile(r"([\w.+-]{1,24}( [a-z-]{1,16})?)?(, [\w.+-]{1,24}( [a-z-]{1,16})?){0,3}")
SUB = {"git", "gh", "npm", "pnpm", "yarn", "docker", "kubectl", "cargo", "brew", "terraform", "aws", "gcloud", "pip", "make"}


def label(a: Action) -> str:
    """What `veto learned` shows for an approval: program names only, never arguments, paths or text."""
    from .canon import canonicalize
    out = []
    for c in canonicalize(a.command or "").commands:
        n = os.path.basename(c[0]) if c else ""
        if not re.fullmatch(r"[\w.+-]{1,24}", n) or "=" in n: continue
        s = next((x for x in c[1:] if not x.startswith("-")), "") if n in SUB else ""
        n += " " + s if re.fullmatch(r"[a-z-]{1,16}", s) else ""
        if n not in out: out.append(n)
    return ", ".join(out[:4])


def learnable(a: Action, v: Verdict) -> bool:
    return v.decision == "ask" and not NEVER & set(v.flags)


def remembered(a: Action, v: Verdict) -> bool:
    """True when this question was already approved often enough and recently enough."""
    k = key(a) if learnable(a, v) else None
    if not k:
        return False
    with _store(False) as d:
        r = d["learned"].get(k)
        return bool(r and r["n"] >= NEED and time.time() - r["last"] < DAYS * 86400)


def asked(a: Action, v: Verdict, use_id, mode) -> None:
    """Veto is about to ask: note it, so an approval can be recognised when the action runs."""
    k = key(a) if use_id and mode in PROMPTS and learnable(a, v) else None
    if k:
        with _store(True) as d:
            now = time.time(); d["pending"] = {i: r for i, r in d["pending"].items() if now - r["t"] < 86400}
            d["pending"][use_id] = {"k": k, "t": now, "cwd": a.cwd, "show": label(a)}


def ran(use_id, mode) -> bool:
    """The action ran after Veto asked, so a person approved it. Returns True if that was counted."""
    if not use_id or mode not in PROMPTS or not os.path.exists(path()):
        return False
    with _store(True) as d:
        q = d["pending"].pop(use_id, None)
        if not q:
            return False
        r = d["learned"].setdefault(q["k"], {"n": 0, "cwd": q["cwd"], "show": q["show"]})
        if time.time() - r.get("last", 0) > DAYS * 86400: r["n"] = 0
        r["n"] += 1; r["last"] = time.time(); return True


def listing() -> list:
    with _store(False) as d:
        return [dict(r, id=k[:8], active=r["n"] >= NEED and time.time() - r["last"] < DAYS * 86400) for k, r in d["learned"].items()]


def forget(prefix: str = "") -> int:
    with _store(True) as d:
        gone = [k for k in d["learned"] if k.startswith(prefix)]
        for k in gone: del d["learned"][k]
        if not prefix: d["pending"] = {}
        return len(gone)
