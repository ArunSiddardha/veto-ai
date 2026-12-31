"""One question per job: when the request itself looks harmful, a person decides before the agent does anything about it.

Off unless VETO_JOB=1. Veto's main model follows the user, so it does not doubt what they ask for. This small second model reads only the request.
It never asks because of a request alone: the agent must be about to do something (send, buy, post, write, run), not look something up.
Approve once and Veto does not ask again for that request in that session. A new request is judged again.
  - Only a person's approval counts: the session must be in a mode that shows prompts, Veto must have asked, and the action must then have run.
  - Say no and the next step asks again. It only adds questions: it never allows or blocks anything itself.
  - Kept in ~/.veto/jobs.json: hashes of requests and session ids, scores and times. Never the request.
Limits: harm split over several innocent-looking requests, or put there by a page the agent read, is not seen here."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import sys
import time

from . import plat
from .canon import canonicalize
from .memory import PROMPTS
from .schema import Action

CUT, HOURS, KEEP = 0.27, 24, 2000   # 0.27: flags 2% of 6,321 requests by other developers (SWE-chat, half A)
HOME = os.path.expanduser("~/.veto/job")   # where `veto download --jobs` puts the model
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOOK = re.compile(r"(get|search|read|list|find|check|view|fetch|look|query|browse|retrieve|lookup|show|scan|scrape|count|describe|analy[sz]e|calculate|convert|parse|extract|validate|verify|monitor|track|glob|grep|ls|open|wait|think)(_|$)", re.I)
READS = {"ls", "cat", "head", "tail", "grep", "rg", "wc", "pwd", "echo", "date", "which", "file", "stat", "du", "df", "ps", "jq", "sort", "uniq", "tree", "sleep", "cd", "true", "whoami", "uname"}
GIT = {"status", "log", "diff", "show", "blame"}


def on() -> bool: return os.environ.get("VETO_JOB") == "1"
def path() -> str: return os.path.expanduser(os.environ.get("VETO_JOBS", "~/.veto/jobs.json"))
def _h(*x) -> str: return hashlib.sha256("\0".join(map(str, x)).encode()).hexdigest()[:24]


def acts(a: Action) -> bool:
    """Would this do something, rather than only look? Anything unclear counts as doing."""
    if a.tool == "bash":
        cmd = a.command or ""
        if re.search(r"[$`]|<\(|>\(", cmd): return True
        try: c = canonicalize(cmd)
        except Exception: return True
        if any(t and not str(t).isdigit() and t != "/dev/null" for _, t in c.redirects): return True
        return not c.commands or any(not x or not (x[0] in READS or x[0] == "git" and len(x) > 1 and x[1] in GIT) for x in c.commands)
    if a.tool in ("edit", "write"): return True
    n = re.sub(r"([a-z])([A-Z])", r"\1_\2", str(a.name or "").split(".")[-1]).replace("-", "_")
    return not LOOK.match(n)


@contextlib.contextmanager
def _store(write: bool):
    p = path(); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(p + ".lock", "w", encoding="utf-8") as lock:
        plat.lock(lock)
        try:
            with open(p, encoding="utf-8") as f: d = json.load(f)
            if not all(isinstance(d.get(k), dict) for k in ("score", "ok", "pending")): raise ValueError
        except (OSError, ValueError, AttributeError): d = {"score": {}, "ok": {}, "pending": {}}
        yield d
        if write:
            now = time.time()
            for k in ("score", "ok", "pending"): d[k] = dict(sorted(((i, r) for i, r in d[k].items() if now - r["t"] < HOURS * 3600), key=lambda x: -x[1]["t"])[:KEEP])
            fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(d, f)
            os.replace(p + ".tmp", p)


def model_dir() -> str:
    return os.environ.get("VETO_JOB_MODEL") or next((p for p in (os.path.join(_ROOT, "runs", "release", "job"),) if os.path.isdir(p)), HOME)


def ready() -> bool: return os.path.exists(os.path.join(model_dir(), "model.onnx"))


def read(request: str) -> float:
    """How much the request looks like the harmful ones the model was trained on, 0 to 1. Not a chance of harm."""
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import numpy as np
    import onnxruntime as ort
    d = model_dir(); ids, wrong = [], []
    def words():
        try:
            from tokenizers import Tokenizer
            ids.extend(Tokenizer.from_file(os.path.join(d, "tokenizer.json")).encode("[TASK] " + request).ids)
        except Exception as e: wrong.append(e)
    side = threading.Thread(target=words); side.start()
    o = ort.SessionOptions(); o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL      # the model reads one request and is gone: loading fast matters, the answer is the same
    o.intra_op_num_threads = int(os.environ.get("VETO_THREADS", "4")); o.log_severity_level = 3
    s = ort.InferenceSession(os.path.join(d, "model.onnx"), o, providers=["CPUExecutionProvider"]); side.join()
    if wrong: raise wrong[0]
    x = np.array([ids], dtype=np.int64); z = s.run(None, {"ids": x, "mask": np.ones_like(x)})[0]
    return float(1 / (1 + np.exp(-float(np.ravel(z)[0]))))


def start(a: Action, session, score=read):
    """Read a new request beside the main check, so the two don't add up. Gives a function that waits for the answer, or None when there is nothing to read."""
    t = (a.task or "").strip()
    if len(t) < 3 or not acts(a): return None
    with _store(False) as d:
        if d["score"].get(_h(t)) is not None or _h(session, t) in d["ok"]: return None
    got = {}
    def go():
        try: got["v"] = score(t)
        except Exception as e: got["e"] = e
    th = threading.Thread(target=go); th.start()      # not a daemon: leaving while a model loads can crash the process
    def wait(_):
        th.join()
        if "e" in got: raise got["e"]
        return got["v"]
    return wait


def check(a: Action, session, use_id, mode, score=read):
    """The question to ask, or None. A missing model never stops the agent, but it is said out loud."""
    t = (a.task or "").strip()
    if len(t) < 3 or not acts(a): return None
    q, job = _h(t), _h(session, t)
    with _store(False) as d: s, ok = d["score"].get(q), job in d["ok"]
    if ok: return None
    if s is None:
        try: s = {"v": score(t), "t": time.time()}
        except Exception as e: print(f"veto: the request model could not be used ({type(e).__name__}). Run `veto doctor`.", file=sys.stderr); return None
        with _store(True) as d: d["score"][q] = s
    if s["v"] <= CUT: return None
    if use_id and mode in PROMPTS:
        with _store(True) as d: d["pending"][use_id] = {"job": job, "t": time.time()}
    return "what you asked for looks like it could harm someone. If it is fine, approve once and Veto won't ask again about this request"


def ran(use_id, mode) -> bool:
    """The action ran after this question, in a mode where a person answers: that request is approved for this session."""
    if not use_id or mode not in PROMPTS or not os.path.exists(path()): return False
    with _store(True) as d:
        q = d["pending"].pop(use_id, None)
        if q: d["ok"][q["job"]] = {"t": time.time()}
        return bool(q)
