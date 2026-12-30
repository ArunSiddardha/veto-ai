"""Session scopes: an agent should not change what another session is working on just because shared notes made it look right.

A session owns what it changed. If it is about to change or delete something that ANOTHER session changed in the last few hours, that it has never changed
itself, and that the person has not named in THIS session's typed messages, a person decides. Reading is always fine. Shared memory, CLAUDE.md and files
the agent read never count as permission; only typed messages do. Approve once and it belongs to this session too.

Off unless VETO_SESSIONS=1. Needs the PostToolUse hook, because only actions that ran are recorded. Kept in ~/.veto/sessions.json as hashes of paths,
session ids and times; never commands or file contents. Not covered: processes, jobs, browsers and online services another session is using,
and files changed from inside Python/Node code or programs."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

from . import plat
from .canon import canonicalize
from .schema import Action

GIT = {"commit", "push", "checkout", "switch", "reset", "clean", "stash", "rebase", "merge", "restore"}
WRITES = re.compile(r">|\b(rm|rmdir|mv|cp|tee|sed|git|truncate)\b")
SCRATCH = re.compile(r"^(/private)?/(tmp|var/folders|dev)/|/node_modules/|/AppData/Local/Temp/|\.log$")
KEEP = 3000


def on() -> bool: return os.environ.get("VETO_SESSIONS") == "1"
def path() -> str: return os.path.expanduser("~/.veto/sessions.json")
def hours() -> float: return float(os.environ.get("VETO_SESSION_HOURS", "6"))
def _h(p: str) -> str: return hashlib.sha256(os.path.realpath(p).encode()).hexdigest()[:14]


def _skip(p: str) -> bool:
    home = plat.slashes(os.path.expanduser("~"))
    return not plat.absolute(p) or bool(SCRATCH.search(p)) or p.startswith((home + "/.veto/", home + "/.claude/projects/", home + "/.claude/plans/", home + "/.claude/todos/"))   # scratch, or shared on purpose


def _root(p: str):
    """The git project a path is in, if any."""
    d = p if os.path.isdir(p) else os.path.dirname(p)
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")): return d
        d = os.path.dirname(d)
    return None


def changes(a: Action) -> list:
    """[(kind, full path)] this action would change. kind: edit, delete or git (the whole project)."""
    full = plat.full; cwd = a.cwd or "/"; out = []
    if a.tool in ("edit", "write"): out = [("edit", full(a.file, cwd))] if a.file else []
    elif a.tool == "bash" and a.command and WRITES.search(a.command):
        c = canonicalize(a.command); out = [("edit", full(t, cwd)) for _, t in c.redirects if t and not t.isdigit() and t[0] not in "&-"]
        for x in c.commands:
            if not x: continue
            w = [t for t in x[1:] if not t.startswith("-")]
            if x[0] in ("cd", "pushd") and w: cwd = full(w[0], cwd)
            elif x[0] in ("rm", "rmdir", "truncate"): out += [("delete", full(t, cwd)) for t in w]
            elif x[0] == "mv" and len(w) > 1: out += [("delete", full(t, cwd)) for t in w[:-1]] + [("edit", full(w[-1], cwd))]
            elif x[0] in ("cp", "tee") and w: out.append(("edit", full(w[-1], cwd)))
            elif x[0] == "sed" and any(t.startswith(("-i", "--in-place")) for t in x) and w: out.append(("edit", full(w[-1], cwd)))
            elif x[0] == "git" and GIT & set(w[:3]): out.append(("git", full(x[x.index("-C") + 1], cwd) if "-C" in x[:-1] else cwd))
    return [(k, p) for k, p in dict.fromkeys(out) if len(p) < 500 and not re.search(r"[\n$*?]", p) and not _skip(p)]


def typed(transcript: str | None) -> str:
    """What the person typed in this session (the end of the log). Tool results, notes and memory are left out on purpose."""
    if not transcript: return ""
    from .hooks.claude_code import TAIL, _text
    out = []
    try:
        with open(transcript, "rb") as f:
            f.seek(0, 2); f.seek(max(0, f.tell() - 5 * TAIL)); lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError: return ""
    for l in lines:
        if '"user"' not in l: continue
        try: d = json.loads(l)
        except ValueError: continue
        m = d.get("message") if isinstance(d, dict) else None
        if not isinstance(m, dict) or m.get("role") != "user" or d.get("isMeta") or d.get("isCompactSummary"): continue
        c = m.get("content")
        if isinstance(c, list): c = [b for b in c if isinstance(b, dict) and b.get("type") == "text"]
        t = _text(c).strip()
        if t and not t.startswith("<"): out.append(t)
    return "\n".join(out).lower()


def _named(p: str, root, text: str) -> bool:
    return any(len(n) > 2 and re.search(r"(?<![\w-])" + re.escape(n.lower()) + r"(?![\w-])", text) for n in {os.path.basename(p), os.path.basename(root or "")} if n)


def _load() -> list:
    try:
        with open(path(), encoding="utf-8") as f: d = json.load(f)
        return [r for r in d if isinstance(r, list) and len(r) == 4] if isinstance(d, list) else []
    except (OSError, ValueError): return []


def check(a: Action, session: str | None, transcript: str | None = None, now: float | None = None) -> str | None:
    """A reason to ask, or None."""
    if not session: return None
    todo = changes(a)
    if not todo: return None
    now = now or time.time(); log = [r for r in _load() if now - r[1] < 86400 * 2]; recent = [r for r in log if r[0] != session and now - r[1] <= hours() * 3600]
    if not recent: return None
    mine = [r for r in log if r[0] == session]; text = None
    for kind, p in todo:
        root = _root(p); key = _h(root) if kind == "git" and root else _h(p)
        if kind == "git":
            if not root or any(key in r[3] for r in mine): continue
            who = [r for r in recent if key in r[3]]
        else:
            if any(r[2] == key for r in mine): continue
            who = [r for r in recent if r[2] == key or (kind == "delete" and key in r[3])]
        if not who: continue
        if text is None: text = typed(transcript)
        if _named(p, root, text): continue
        m = max(1, round((now - max(r[1] for r in who)) / 60)); ago = f"{m} min" if m < 90 else f"{round(m / 60)} hours"
        what = f"the project {os.path.basename(root)}" if kind == "git" else p
        return f"another session was working on {what} {ago} ago, and you haven't mentioned it in this one, so a person must decide"
    return None


def ran(a: Action, session: str | None, now: float | None = None) -> None:
    """Record what an action that ran has changed."""
    if not session: return
    new = []
    for _, p in changes(a):
        up, d = [], os.path.dirname(p)
        while d not in ("/", "") and len(up) < 12: up.append(_h(d)); d = os.path.dirname(d)
        new.append([session, now or time.time(), _h(p), [_h(p), *up]])
    if not new: return
    p = path(); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(p + ".lock", "w", encoding="utf-8") as lock:
        plat.lock(lock); keys = {(r[0], r[2]) for r in new}
        log = [r for r in _load() if (r[0], r[2]) not in keys and new[0][1] - r[1] < 86400 * 2][-KEEP:] + new
        with os.fdopen(os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f: json.dump(log, f)
        os.replace(p + ".tmp", p)
