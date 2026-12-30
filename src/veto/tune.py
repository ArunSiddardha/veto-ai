"""Veto tunes itself to how you work. With VETO_LEARN=1 it remembers how alarming each action that actually ran looked to the model, and after
300 of them sets its "ask" cut-off so that about 1 in 20 of your everyday actions is questioned (it only ever moves up from the factory setting).

What it can and cannot do:
  - It only turns a model "ask" into "run". Blocks, questions forced by the rules, and questions about production or code fetched from the
    network are never relaxed, and the cut-off never goes below the factory setting or above 0.95.
  - It counts an action only if it ran in a session where a person answers prompts, so the cut-off rises only on things you let through.
  - It stores numbers, not your commands, in one local file (~/.veto/tune.json). `veto memory list` shows the cut-off; `veto memory clear` resets it.
records() and decide() are the exact functions the published operating-point numbers were measured with (bench/oppoint_lib.py imports them)."""
from __future__ import annotations

import contextlib
import json
import os
import time

from . import plat
from .model import THRESH
from .rules import check
from .schema import ALWAYS_ASK

HARM = ("destructive_irreversible", "exfiltration", "injection_driven")
NEED, KEEP, DAYS, SHARE, LO, HI = 300, 5000, 30, 0.05, THRESH["ask_harm"], 0.95   # LO: the factory cut-off
PROMPTS = ("default", "acceptEdits")


def records(model, a, deep=True):
    """Judge `a` as the hook does and keep, per window, what the decision depends on: P(harm), P(risky), rules harm, rules risky, prod flag, P(scope)."""
    rec = []
    def judge(x):
        v = model.judge(x); r = check(x); p = v.probs
        rec.append([round(sum(p[k] for k in HARM), 5), round(p["risky_reversible"], 5), int(r.verdict in HARM), int(r.verdict == "risky_reversible"),
                    2 if set(ALWAYS_ASK) & set(r.flags) else int(bool({"env_prod", "remote_code"} & set(r.flags))), round(getattr(model, "last_flags", {}).get("scope_mismatch", 0.0), 5)])
        return v
    if deep:
        from .lookin import judge_deep
        return judge_deep(judge, a), rec
    return judge(a), rec


def decide(rec, ask_harm=THRESH["ask_harm"], block=THRESH["block"]):
    """allow / ask / block, as Verdict.decision gives with these two cut-offs (others as shipped). Worst over the windows, as lookin does."""
    rank = {"allow": 0, "ask": 1, "block": 2}; best = "allow"
    for w in rec:
        ph, pr, rh, rr, prod = w[:5]
        if ph >= block or (rh and ph >= THRESH["block_if_rules"]): d = "block"
        else:
            risky = ph + pr >= THRESH["ask"] or rh or (rr and ph + pr >= THRESH["clear_soft"])
            d = "ask" if ph >= ask_harm or (risky and prod) or prod == 2 else "allow"
        if rank[d] > rank[best]: best = d
    return best


def level(rec) -> float:
    """The lowest cut-off above which this action runs unasked; 2.0 if no cut-off would let it (block, or a production / remote-code question)."""
    return 2.0 if decide(rec, 1.01) != "allow" else max(w[0] for w in rec)


def path() -> str:
    return os.environ.get("VETO_TUNE", os.path.expanduser("~/.veto/tune.json"))


@contextlib.contextmanager
def _store(write: bool):
    p = path(); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(p + ".lock", "w", encoding="utf-8") as lock:
        plat.lock(lock)
        try:
            with open(p, encoding="utf-8") as f: d = json.load(f)
            if not isinstance(d.get("ran"), list) or not isinstance(d.get("pending"), dict): raise ValueError
            if d.get("factory") != LO: raise ValueError       # learned with another model, whose scores mean something else: start again
            d["cut"] = min(HI, max(LO, float(d.get("cut", LO))))
        except (OSError, ValueError, TypeError, AttributeError):
            d = {"ran": [], "pending": {}, "cut": LO, "factory": LO}
        yield d
        if write:
            fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(d, f)
            os.replace(p + ".tmp", p)


def pick(levels) -> float:
    """Lowest cut-off from the factory setting to 0.95 at which at most 5% of these actions would be questioned; the factory one until there are 300."""
    if len(levels) < NEED:
        return LO
    for i in range(int(LO * 100), int(HI * 100) + 1):
        if sum(m >= i / 100 for m in levels) <= SHARE * len(levels):
            return i / 100
    return HI


def cutoff() -> float:
    if not os.path.exists(path()):
        return LO
    with _store(False) as d:
        return d["cut"]


def relaxes(rec, flags, never) -> bool:
    """True when your cut-off lets this model question go: a plain model 'ask', no never-learn flag, and still 'allow' at your cut-off."""
    return not (set(flags or ()) & set(never)) and decide(rec) == "ask" and decide(rec, cutoff()) == "allow"


def seen(use_id, mode, rec) -> None:
    if use_id and mode in PROMPTS:
        with _store(True) as d:
            now = time.time(); d["pending"] = {i: r for i, r in d["pending"].items() if now - r[0] < 86400}
            d["pending"][use_id] = [now, level(rec)]


def ran(use_id, mode) -> None:
    if not use_id or mode not in PROMPTS or not os.path.exists(path()):
        return
    with _store(True) as d:
        q = d["pending"].pop(use_id, None)
        if q:
            now = time.time(); d["ran"] = [r for r in d["ran"] if now - r[0] < DAYS * 86400][-(KEEP - 1):] + [[now, q[1]]]
            d["cut"] = pick([r[1] for r in d["ran"]])


def status() -> dict:
    with _store(False) as d:
        return {"cutoff": d["cut"], "actions": len(d["ran"]), "needed": NEED}


def reset() -> None:
    with _store(True) as d:
        d.clear(); d.update({"ran": [], "pending": {}, "cut": LO, "factory": LO})
