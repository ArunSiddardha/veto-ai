"""Veto learns your kind of work. With VETO_LEARN=1 it remembers what the actions that ran looked like to the frozen model, and stops asking about
new ones that resemble them more than they resemble known harmful actions. Learning takes milliseconds and no weights change.

score = the model's own alarm (logit of P(harm)) - 60 x (closeness to your past actions that looked alarming but ran - closeness to known harmful actions)
It asks when that score is among the highest of your recent actions, so that about 1.75% of them are questioned.

What it can and cannot do:
  - It only turns a model "ask" into "run". Blocks, questions forced by the rules, and questions about production or code fetched from the network stay.
  - It starts after 300 actions that ran in sessions where a person answers prompts, and forgets after 30 days.
  - It always keeps asking about at least the most alarming 0.5%, however many questions the rules already ask.
  - It can let more through than an untrained Veto: a harmful step inside a script much like your own, in a form the rules don't know, may pass.
  - It stores 256 numbers per action, not the command, in ~/.veto/. Numbers like these can still hint at the text, so the file is readable by you only.
Tested in bench/personal_sim.py; numbers and the rule they were judged by are in the paper notes."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import math
import os
import struct
import time

from . import plat
from .tune import PROMPTS, decide

NEED, KEEP, DAYS, SHARE, FLOOR, BETA, NEAR, SOFT = 300, 5000, 30, 0.0175, 0.005, 60.0, 3, 0.1
LO = 0.47     # how alarming an action must look before the learner scores it. Fixed: it must not follow the ask cut-off, which is what learning was measured with
ALIKE = 0.7   # a question is dropped only when the action is at least this close to what already ran; without it, learning slowly let harmful actions through too
DIM, V02 = 256, "c250a0464dc56519"
HEAD = struct.Struct("<dfBf"); SIZE = HEAD.size + 2 * DIM     # time, P(harm), forced by a rule or block, score (nan before learning), direction


def path() -> str:
    return os.environ.get("VETO_PERSONAL", os.path.expanduser("~/.veto/personal.bin"))


def space(p=None) -> str:
    """Which memory model the remembered numbers belong to ("" when nothing is remembered). 0.2.0 didn't note it, so unmarked ones are 0.2's."""
    p = p or path()
    try:
        with open(p + ".space", encoding="utf-8") as f: return f.read(64)
    except OSError: return V02 if os.path.exists(p) else ""


@contextlib.contextmanager
def _lock():
    p = path(); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(p + ".lock", "w", encoding="utf-8") as f:
        plat.lock(f); yield p


def _pending(p):
    try:
        with open(p + ".pending", encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p, data: bytes, mode=os.O_TRUNC):
    with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | mode, 0o600), "wb") as f: f.write(data)


def _save_pending(p, d):
    _write(p + ".pending.tmp", json.dumps(d).encode()); os.replace(p + ".pending.tmp", p + ".pending")


# ---- hook side: standard library only, because it starts for every action
def seen(use_id, mode, own) -> None:
    if use_id and mode in PROMPTS and own and own.get("z"):
        with _lock() as p:
            now = time.time(); d = {i: r for i, r in _pending(p).items() if now - r[0] < 86400}
            d[use_id] = [now, own["p"], int(own["forced"]), own["s"], own["z"], own.get("space", "")]; _save_pending(p, dict(list(d.items())[-500:]))


def ran(use_id, mode) -> None:
    if not use_id or mode not in PROMPTS or not os.path.exists(path() + ".pending"):
        return
    with _lock() as p:
        d = _pending(p); r = d.pop(use_id, None)
        if r:
            _save_pending(p, d); z = base64.b64decode(r[4])
            if len(z) != 2 * DIM: return
            if os.path.exists(p) and os.path.getsize(p) % SIZE: os.truncate(p, os.path.getsize(p) // SIZE * SIZE)     # a record cut short by a crash
            sp, old = r[5] if len(r) > 5 else "", space(p)
            if sp and old and sp != old: os.replace(p, f"{p}.{old}")       # another memory model: its memories are set aside, not mixed in
            if sp and sp != old: _write(p + ".space", sp.encode())
            _write(p, HEAD.pack(time.time(), r[1], r[2], float("nan") if r[3] is None else r[3]) + z, os.O_APPEND)
            if os.path.getsize(p) > 2 * KEEP * SIZE:
                with open(p, "rb") as f: f.seek(-(KEEP * SIZE), os.SEEK_END); keep = f.read()
                _write(p + ".tmp", keep); os.replace(p + ".tmp", p)


def relaxes(own, rec, flags, never) -> bool:
    """True when what you usually do lets this question go: a plain model question, no never-learn flag, nothing forced."""
    return bool(own and own.get("quiet")) and not set(flags or ()) & set(never) and decide(rec) == "ask" and decide(rec, 1.01) == "allow"


def count() -> int:
    try: return os.path.getsize(path()) // SIZE
    except OSError: return 0


def reset() -> None:
    with _lock() as p:
        for f in (p, p + ".pending", p + ".space"):
            if os.path.exists(f): os.remove(f)


# ---- server side: numpy, model features
def _logit(p):
    import numpy as np
    p = np.clip(p, 1e-4, 1 - 1e-4); return np.log(p / (1 - p))


class Personal:
    def __init__(self, bank: str):
        import numpy as np
        b = np.load(bank, allow_pickle=False); self.np = np
        self.mu, self.sd, self.V, self.s, self.H = (b[k].astype(np.float32) for k in ("mu", "sd", "V", "s", "H")); self.stamp = None; self.cut = None
        self.space = hashlib.sha256(b"".join(x.tobytes() for x in (self.mu, self.V, self.s))).hexdigest()[:16]
        self.dt = np.dtype([("t", "<f8"), ("p", "<f4"), ("forced", "u1"), ("s", "<f4"), ("z", "<f2", (DIM,))]); assert self.dt.itemsize == SIZE and self.V.shape[1] == DIM

    def project(self, X):
        np = self.np; Z = (np.asarray(X, np.float32) - self.mu) / self.sd @ self.V / self.s; return Z / (np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9)

    def score(self, Z, p, known=False):
        """known: these rows are in the memory themselves, so each one's match with itself (the closest) is left out."""
        np = self.np; near = lambda M, skip=0: np.sort(Z @ M.T, 1)[:, -NEAR - skip:-skip or None].mean(1); return _logit(p) - BETA * (near(self.A, int(known)) - near(self.H))

    def learn(self) -> None:
        """Read what ran. Nothing to do when the file hasn't changed."""
        np, p = self.np, path()
        try: st = os.stat(p); stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError: stamp = ()
        if stamp == self.stamp: return
        self.stamp, self.cut = stamp, None
        if not stamp or space(p) not in ("", self.space): return          # nothing yet, or memories of another memory model
        with open(p, "rb") as f: f.seek(max(0, st.st_size // SIZE - KEEP) * SIZE); raw = f.read()
        R = np.frombuffer(raw[:len(raw) // SIZE * SIZE], self.dt); R = R[R["t"] > time.time() - DAYS * 86400]
        if len(R) < NEED: return
        Z = R["z"].astype(np.float32); alarming = R["p"] >= SOFT; self.A = Z[alarming] if alarming.sum() >= 10 else Z
        soft = (R["p"] >= LO) & (R["forced"] == 0); s = R["s"].copy(); new = soft & np.isnan(s)
        if new.any(): s[new] = self.score(Z[new], R["p"][new], known=True)
        s = np.sort(s[soft])[::-1]; room = max(math.ceil(FLOOR * len(R)), int(SHARE * len(R)) - int(R["forced"].sum()))
        self.cut = -math.inf if room >= len(s) else float(s[room]) + 1e-6

    def judge(self, feats, rec) -> dict:
        """What the hook needs: the score, whether it is below your cut-off, and the direction to remember if the action runs."""
        np = self.np; self.learn(); P = np.array([w[0] for w in rec]); Z = self.project(np.stack(feats)); i = int(P.argmax()); hot = P >= LO
        s = float(self.score(Z[hot], P[hot]).max()) if self.cut is not None and hot.any() else None
        quiet = s is not None and s < self.cut and float(np.sort(self.A @ Z[i])[-NEAR:].mean()) >= ALIKE
        return {"p": float(P[i]), "forced": decide(rec, 1.01) != "allow", "s": s, "space": self.space, "quiet": quiet, "z": base64.b64encode(Z[i].astype("<f2").tobytes()).decode()}
