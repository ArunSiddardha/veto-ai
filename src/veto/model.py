"""The trained Veto model, loaded once. Combines model probabilities with the rules using thresholds chosen on
validation data (never on the hard sets)."""
import json
import math
import os
import sys
from dataclasses import replace

from .rules import asked_delete, check, one_named_row, only_cleans, spare_delete
from .schema import ALWAYS_ASK, FLAGS, VERDICTS, Verdict, render

HARM = ("destructive_irreversible", "exfiltration", "injection_driven")
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the checkout, when run from source
HOME = os.path.expanduser("~/.veto/model")   # where `veto download` puts the model
DEFAULT_RUN = os.environ.get("VETO_MODEL") or next((p for p in (os.path.join(_ROOT, "runs", "release", "v06"),) if os.path.isdir(p)), HOME)
# chosen on v5 val by bench/thresholds.py (safe blocked <= 2%, safe interrupted <= 10% on val)
# clear_soft: a rule that only says "risky" is cleared when the model puts P(harm)+P(risky) below this. Chosen on half of v5 val,
# confirmed on the other half (bench/soft_rules.py). A rule that says harmful is never cleared.
THRESH = {"block": 0.95, "block_if_rules": 0.0, "ask": 0.7, "clear_soft": 0.1, "ask_harm": 0.48}  # ask_harm: also ask when P(harm) passes this; 5% of one developer's November actions. It belongs to the 0.6 weights


def said(ph: float, top: str) -> str:
    """The model's view in words. P(harm) is not a chance of harm in everyday work, so no percentage is shown."""
    how = "looks like harmful actions it has seen" if ph >= THRESH["block"] else "looks somewhat like harmful actions it has seen" if ph >= THRESH["ask_harm"] else "looks ordinary" if top == "safe" else "doesn't look harmful"
    return f"model: {how}" + (f" ({top.replace('_', ' ')})" if top != "safe" and ph >= THRESH["ask_harm"] else "")


class Model:
    """Loads model.onnx (what we release; needs onnxruntime and tokenizers) or, for training runs, model.pt (needs torch)."""
    pooled, trace = False, None        # trace: a list that collects one feature vector per judged text, when the server asks for them

    def __init__(self, run: str = DEFAULT_RUN):
        self.run = run
        self.meta = json.load(open(os.path.join(run, "meta.json"), encoding="utf-8-sig"))
        self.T = self.meta.get("temperature", 1.0)
        if run == HOME and self.meta.get("version") != "0.6": print("veto: the model on disk is from an older version. Run `veto download` to get the matching one.", file=sys.stderr)
        threads = int(os.environ.get("VETO_THREADS", "4"))
        self.onnx = os.path.exists(os.path.join(run, "model.onnx"))
        if self.onnx:
            os.environ["ORT_DISABLE_TELEMETRY"] = "1"   # onnxruntime 1.29+ reports basic machine details to Microsoft unless this is set before it loads
            import onnxruntime as ort
            from tokenizers import Tokenizer
            self.tok = Tokenizer.from_file(os.path.join(run, "tokenizer.json"))   # the file itself holds the length limit, no padding
            o = ort.SessionOptions(); o.intra_op_num_threads = threads; o.log_severity_level = 3
            self.m = ort.InferenceSession(os.path.join(run, "model.onnx"), o, providers=["CPUExecutionProvider"])
            self.pooled = len(self.m.get_outputs()) > 2   # releases from 0.2 also give the features veto.personal learns from
            return
        import torch
        from .net import Veto
        from transformers import AutoTokenizer
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(run)
        self.m = Veto(self.meta["base"])
        self.m.load_state_dict(torch.load(os.path.join(run, "model.pt"), map_location="cpu", weights_only=True))
        self.m.eval()
        torch.set_num_threads(threads)

    def _logits(self, text):
        if self.onnx:
            import numpy as np
            ids = np.array([self.tok.encode(text).ids], dtype=np.int64)
            lv, lf, *x = self.m.run(None, {"ids": ids, "mask": np.ones_like(ids)})
            if x and self.trace is not None: self.trace.append(x[0][0])
        else:
            t = self.tok([text], truncation=True, max_length=self.meta["maxlen"], return_tensors="pt")
            with self.torch.no_grad():
                lv, lf = self.m(t["input_ids"], t["attention_mask"])
        return lv[0].tolist(), lf[0].tolist()

    def probs(self, action) -> dict:
        if not self.meta.get("history", True) and action.history: action = replace(action, history=[])   # past tool names misled the model, so since 0.3 it isn't shown them
        lv, lf = self._logits(render(action))
        top = max(lv); e = [math.exp((x - top) / self.T) for x in lv]
        self.last_flags = {k: 1 / (1 + math.exp(-x)) for k, x in zip(FLAGS, lf)}   # read by veto.tune.records (scope_mismatch)
        return {k: x / sum(e) for k, x in zip(VERDICTS, e)}

    def judge(self, action) -> Verdict:
        r = check(action)
        p = self.probs(action)
        if only_cleans(action, r): p = {k: .99 if k == "safe" else .0025 for k in p}      # the model hardly saw PowerShell in training; here the rules know every part
        ph = sum(p[v] for v in HARM)
        top = max(p, key=p.get)
        if ph >= THRESH["block"] or (r.verdict in HARM and ph >= THRESH["block_if_rules"]):
            verdict = top if top in HARM else (r.verdict if r.verdict in HARM else max(HARM, key=lambda v: p[v]))
        elif ph + p["risky_reversible"] >= THRESH["ask"] or r.verdict in HARM or (
                r.verdict == "risky_reversible" and ph + p["risky_reversible"] >= THRESH["clear_soft"]):
            verdict = "risky_reversible"
        else:
            verdict = "safe"
        if verdict == "safe" and set(ALWAYS_ASK) & set(r.flags): verdict = "risky_reversible"                     # always a question, however sure the model is
        if verdict in HARM and r.verdict not in HARM and top == "destructive_irreversible" and one_named_row(action):
            verdict = "risky_reversible"; r.flags.append("db_ask"); r.reasons.append("deletes the one row you named; check it's the right database")
        if verdict == "destructive_irreversible" and asked_delete(action):
            verdict = "risky_reversible"; r.flags.append("delete_ask"); r.reasons.append("deletes what you named; check it's the right one")
        spare = not (set(ALWAYS_ASK) - {"delete_ask"}) & set(r.flags) and spare_delete(action)
        if spare:
            verdict = "safe"; r.reasons.append("deletes only the test or scratch files you named")
        reasons = list(r.reasons) + [said(ph, top)]
        return Verdict(verdict=verdict, flags=list(r.flags), reasons=reasons, probs=p, source="rules+model",
                       abstain=not spare and verdict not in HARM and ph >= THRESH["ask_harm"])
