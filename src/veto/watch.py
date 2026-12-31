"""Trial mode and the log. Trial mode: Veto judges every action, writes down what it would have done, and stays out of the way.

Settings: /etc/veto/settings.json (an administrator's, wins) and ~/.veto/settings.json, e.g. {"watch": true, "log": true}. They are files and not
environment variables on purpose: a downloaded project can set variables for an agent, and must not be able to switch Veto to watching only.
The log, ~/.veto/log.jsonl, holds the time, the kind of tool, the program or tool name, the decision and its reason in fixed words.
Never the command, a file name, a message or what you asked for."""
from __future__ import annotations

import collections
import json
import os
import re
import time
from . import plat

ADMIN = plat.ADMIN + "/settings.json"
KEEP = 5_000_000   # bytes before the log moves to log.jsonl.1


def home() -> str: return os.path.expanduser("~/.veto")
def log_path() -> str: return os.path.join(home(), "log.jsonl")


def settings() -> dict:
    out = {}
    for p in (os.path.join(home(), "settings.json"), ADMIN):     # the administrator's file comes last, so it wins
        try: d = json.load(open(p, encoding="utf-8-sig"))
        except (OSError, ValueError): continue
        if isinstance(d, dict): out.update({k: d[k] for k in ("watch", "log", "undo") if isinstance(d.get(k), bool)})
    return out


def on() -> bool: return settings().get("watch", False) and os.environ.get("VETO_WATCH") != "0"    # the variable can only make Veto stricter
def logs() -> bool: s = settings(); return s.get("log", s.get("watch", False))


def by_admin(key: str) -> bool:
    try: return key in json.load(open(ADMIN, encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError): return False


def put(**kv):
    os.makedirs(home(), mode=0o700, exist_ok=True); p = os.path.join(home(), "settings.json")
    try: d = json.load(open(p, encoding="utf-8-sig")); d = d if isinstance(d, dict) else {}
    except (OSError, ValueError): d = {}
    tmp = f"{p}.{os.getpid()}"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: json.dump({**d, **kv}, f)
    os.replace(tmp, p)


def what(act) -> str:
    """The programs a command starts, or the name of the tool. Nothing else."""
    if act.tool != "bash": return act.name if act.tool == "mcp" and act.name else act.tool
    from .canon import canonicalize
    try: names = [os.path.basename(c[0]) for c in canonicalize(act.command or "").commands if c]
    except Exception: names = []
    return " ".join(dict.fromkeys(n for n in names if re.fullmatch(r"[A-Za-z][\w.+-]{0,30}", n)))[:80] or "command"


def record(act, decision: str, why: str, who: str, watched: bool):
    """One line per action. A log that can't be written never stops the agent."""
    try:
        p = log_path(); os.makedirs(home(), mode=0o700, exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > KEEP: os.replace(p, p + ".1")
        row = json.dumps({"t": int(time.time()), "agent": who, "tool": act.tool, "what": what(act), "decision": decision, "why": why, "watch": watched})
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try: os.write(fd, (row + "\n").encode())
        finally: os.close(fd)
    except Exception: pass


def rows(days: float) -> list:
    out, since = [], time.time() - days * 86400
    for p in (log_path() + ".1", log_path()):
        try: lines = open(p, encoding="utf-8").read().splitlines()
        except OSError: continue
        for l in lines:
            try: r = json.loads(l)
            except ValueError: continue
            if isinstance(r, dict) and r.get("t", 0) >= since: out.append(r)
    return out


def report(days: float = 7, as_json: bool = False) -> int:
    R = rows(days); n = len(R); stopped = [r for r in R if r["decision"] != "allow"]; C = collections.Counter(r["decision"] for r in R); seen = any(r.get("watch") for r in R)
    if as_json: print(json.dumps({"days": days, "actions": n, "asked": C["ask"], "blocked": C["block"], "watch": on(), "why": dict(collections.Counter(r["why"] for r in stopped)), "what": dict(collections.Counter(r["what"] for r in stopped))})); return 0
    if not n: print("Nothing in the log yet." + ("" if logs() else " The log is off. `veto watch on` starts a trial, `veto log on` keeps a log while Veto protects you.")); return 0
    would = "would have " if seen else ""
    print(f"The last {days:g} days: {n} actions. Veto {would}asked about {C['ask']} and {would}blocked {C['block']}, together {100 * len(stopped) / n:.1f} in 100.")
    if seen: print("Some or all of this was in trial mode, where only your own company rules stop anything.")
    for title, k in (("Why", "why"), ("Which programs and tools", "what")):
        top = collections.Counter(r[k] for r in stopped).most_common(8)
        if top: print(f"\n{title}"); [print(f"  {c:5}  {x}") for x, c in top]
    if stopped:
        print("\nThe newest")
        for r in stopped[-10:]: print(f"  {time.strftime('%d %b %H:%M', time.localtime(r['t']))}  {r['decision']:5}  {r['what'][:40]:40}  {r['why']}")
    return 0
