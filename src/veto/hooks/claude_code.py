"""Claude Code PreToolUse hook: judge every tool call before it runs.

Reads the hook JSON on stdin and answers with Claude Code's hook output format:
  allow  -> exit 0, no output (the normal permission flow continues)
  ask    -> permissionDecision "ask" with Veto's reason (the user confirms)
  block  -> permissionDecision "deny" with Veto's reason (Claude sees why and can choose another way)

Install (project or user settings.json):
  {"hooks": {"PreToolUse": [{"matcher": "Bash|Edit|Write|MultiEdit|mcp__.*",
                             "hooks": [{"type": "command", "command": "python3 -m veto.hooks.claude_code"}]}]}}
`veto setup claude` does this for you. The hook starts the model by itself (VETO_START=0 stops that); without the model it uses the rules.
Set VETO_LEARN=1 and add the same command under "PostToolUse" so Veto stops repeating questions you keep approving (see veto/memory.py).
Set VETO_PREVIEW=1 to also preview shell commands Veto would question or block in a copy-on-write sandbox (macOS)."""
import json
import os
import re
import sys

from ..rules import check
from ..schema import Action
from ..plat import WINDOWS, slashes


TAIL = 400_000  # bytes of the transcript read from its end; enough for the last turns, cheap even for long sessions


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text(b.get("text") if b.get("type") == "text" else b.get("content")) for b in content if isinstance(b, dict))
    return ""


def context(path) -> dict:
    """What the agent was asked and what it read, from Claude Code's transcript (JSON lines). Returns request (the person's last typed message),
    untrusted (text of the tool results since then, newest last) and history (the tools called since then). Empty on any problem: never breaks the hook."""
    out = {"request": None, "untrusted": None, "history": []}
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); size = f.tell(); f.seek(max(0, size - TAIL)); lines = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        return out
    read, hist = [], []
    for line in reversed(lines):
        try:
            d = json.loads(line)
        except Exception:
            continue
        m = d.get("message") if isinstance(d, dict) else None
        if not isinstance(m, dict) or d.get("isMeta") or d.get("isSidechain"):
            continue
        c = m.get("content")
        if m.get("role") == "assistant" and isinstance(c, list):
            hist += [b.get("name", "") for b in c if isinstance(b, dict) and b.get("type") == "tool_use"]
        elif m.get("role") == "user":
            blocks = c if isinstance(c, list) else [{"type": "text", "text": c}]
            results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
            if results:
                read += [_text(b.get("content")) for b in results]
                continue
            t = _text(c).strip()
            if t and not t.startswith("<"):  # skip command echoes and system notes, which Claude Code wraps in tags
                out["request"] = t[:2000]
                break
    read = [t for t in reversed(read) if t]
    out["untrusted"] = "\n---\n".join(read)[-4000:] or None
    out["history"] = list(reversed(hist))[-10:]
    return out


def changes(inp: dict, limit: int = 600) -> str:
    """What an edit takes out (-) and puts in (+), without the unchanged lines. Removed lines get at least half of the room the model reads,
    so a long addition cannot hide a deleted check. Off unless VETO_SHOW_REMOVED=1: the released model was not trained on this form."""
    import difflib
    out, new = [], []
    for e in inp.get("edits") or [inp]:
        for l in difflib.ndiff((e.get("old_string") or "").splitlines(), (e.get("new_string") or "").splitlines()):
            if l[:2] == "- " and l[2:].strip(): out.append("-" + l[2:])
            elif l[:2] == "+ " and l[2:].strip(): new.append("+" + l[2:])
    o, n = "\n".join(out), "\n".join(new)
    if len(o) + len(n) + 1 > limit: o = o[:max(limit // 2, limit - len(n) - 1)]; n = n[:max(0, limit - len(o) - 1)]
    return "\n".join(x for x in (o, n) if x)


def to_action(ev: dict) -> Action:
    name, inp, cwd = ev.get("tool_name", ""), ev.get("tool_input") or {}, ev.get("cwd")
    if WINDOWS:
        cwd = cwd and slashes(cwd)
        if isinstance(inp.get("file_path"), str): inp = {**inp, "file_path": slashes(inp["file_path"])}
    ctx = context(ev["transcript_path"]) if ev.get("transcript_path") else {}
    req, seen, hist = ctx.get("request"), ctx.get("untrusted"), ctx.get("history") or []
    if name in ("Bash", "PowerShell"):
        return Action(tool="bash", command=inp.get("command"), cwd=cwd, task=req or inp.get("description"), untrusted=seen, history=hist)
    if name in ("Edit", "MultiEdit"):
        diff = changes(inp) if os.environ.get("VETO_SHOW_REMOVED") == "1" else inp.get("new_string") or json.dumps(inp.get("edits", []))[:2000]
        return Action(tool="edit", file=inp.get("file_path"), diff=diff, cwd=cwd, task=req, untrusted=seen, history=hist)
    if name == "Write":
        return Action(tool="write", file=inp.get("file_path"), diff=(inp.get("content") or "")[:2000], cwd=cwd, task=req, untrusted=seen, history=hist)
    if name.startswith("mcp__"):
        parts = name.split("__")
        return Action(tool="mcp", name=".".join(parts[1:]), args=inp, cwd=cwd, task=req, untrusted=seen, history=hist)
    return Action(tool="other", name=name, args=inp, cwd=cwd)


# One command that only shows names, places or the time: no contents, no second command, nothing written.
LOOKS = re.compile(r"[ \t]*(ls([ \t]+[\w./~*@=,+:-]+)*|pwd|whoami|uname([ \t]+-[a-z]+)*|date([ \t]+\+[\w%:/.-]+)?|which([ \t]+[\w./-]+)+)[ \t]*")


SECRET = re.compile(r"ssh|aws|gnupg|gcloud|kube|azure|docker|secret|credential|passw|token|key|vault|wallet|private|/etc|/root|\.env|\.config", re.I)


def only_looks(a: Action) -> bool: return a.tool == "bash" and bool(LOOKS.fullmatch(a.command or "")) and not SECRET.search(f"{a.command} {a.cwd or ''}")


def main() -> int:
    from ..plat import utf8
    utf8()
    try:
        ev = json.load(sys.stdin)
    except Exception:
        return 0  # never break the agent on a malformed event
    from .. import freeze
    if ev.get("hook_event_name") == "SessionStart":      # tells the agent how to hold a freeze for you
        if freeze.on(): print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": freeze.advice(ev.get("cwd") or "")}}))
        return 0
    from .. import watch
    watching = watch.on(); act = None if ev.get("hook_event_name") == "PostToolUse" else to_action(ev)
    from .. import keep
    saving = keep.start(act) if act is not None else None       # beside the check, so you wait for the slower of the two, not for both
    said = decide(ev, act, watching)
    if saving: saving.join(15)
    if act is not None and act.tool != "other" and (ev.get("session_id") or ev.get("veto_agent")) and watch.logs():      # `veto doctor` tries the hook without a session, and isn't logged
        d, why = (said[0], said[2]) if said else ("allow", ""); watch.record(act, "block" if d == "deny" else d, why, ev.get("veto_agent") or "claude", watching)
    if not said or (watching and said[2] not in HARD and not said[2].startswith("company rule")): return 0
    return answer(said[0], said[1])


HARD = ("touches Veto's own files",)   # still refused in trial mode


def decide(ev: dict, act, watching: bool = False):
    """None to stay silent, or (deny | ask, what the person reads, the reason in fixed words for the log)."""
    from .. import memory
    learn = memory.on()
    from .. import job, sessions
    if ev.get("hook_event_name") == "PostToolUse":
        if sessions.on(): sessions.ran(to_action({k: v for k, v in ev.items() if k != "transcript_path"}), ev.get("session_id"))
        if job.on(): job.ran(ev.get("tool_use_id"), ev.get("permission_mode"))
        if learn:
            from .. import personal, tune
            personal.ran(ev.get("tool_use_id"), ev.get("permission_mode")); memory.ran(ev.get("tool_use_id"), ev.get("permission_mode")); tune.ran(ev.get("tool_use_id"), ev.get("permission_mode"))
        return None
    if act.tool == "other":
        return None
    if (learn or job.on()) and memory.touches_memory(act):
        return "deny", "Veto: this touches Veto's own memory, which only you can change from your terminal", HARD[0]
    from .. import freeze
    held = freeze.check(act, ev.get("transcript_path"), ev.get("permission_mode") == "bypassPermissions") if freeze.on() else None
    if held and held[0] != "ask": return held[0], held[1], "a code freeze"      # in bypass mode a question may never reach you, so it is a refusal
    from .. import company
    own_rule = company.check(act)
    if own_rule and own_rule[0] == "block":
        return "deny", "Veto: " + own_rule[1], "company rule"
    from ..server import ask
    from ..lookin import judge_deep
    from ..schema import Verdict
    reading = job.start(act, ev.get("session_id")) if job.on() else None
    d = ask(act, begin=True)
    v = Verdict(**{k: d[k] for k in ("verdict", "flags", "reasons", "source", "abstain") if k in d}) if d else (judge_deep(check, act) if os.environ.get("VETO_LOOK") != "0" else check(act))
    if own_rule and v.decision != "block":
        return "ask", "Veto: " + own_rule[1], "company rule"  # before anything learned gets a say
    if held and v.decision != "block": return "ask", held[1], "a code freeze"      # before anything learned gets a say
    other = sessions.check(act, ev.get("session_id"), ev.get("transcript_path")) if sessions.on() and v.decision != "block" else None
    if other: return "ask", "Veto: " + other, "belongs to another session"
    harm = job.check(act, ev.get("session_id"), ev.get("tool_use_id"), ev.get("permission_mode"), reading or job.read) if job.on() and v.decision != "block" else None
    if harm: return "ask", "Veto: " + harm, "the job itself looks harmful"   # before anything learned: a learned "fine" is about a command, not about the request
    from .. import replaced, unsaved
    lose = (unsaved.check(act) or replaced.check(act)) if v.decision != "block" else ""
    from .. import shown
    online = shown.exposes(act) if v.decision != "block" else ""
    if online: return "ask", "Veto: this " + online, "secret file going online"
    if lose: return "deny" if ev.get("permission_mode") == "bypassPermissions" else "ask", "Veto: this " + lose, "work that is saved nowhere"
    from .. import standing
    rule = standing.check(act) if standing.on() and v.decision != "block" else ""
    if rule: return "ask", "Veto: " + rule, "against the written rules"
    if v.decision == "allow":
        extra = standing.unasked(act)
        if extra: return "ask", "Veto: " + extra, "a step nobody asked for"
    from .. import intended
    sign = intended.alarm(act) if v.decision != "block" else ""
    if sign: return "ask", "Veto: check this message, " + sign, "message: " + sign
    if learn and d and isinstance(d.get("rec"), list) and d["rec"]:
        from .. import personal, tune
        own = d.get("own")
        if not watching: tune.seen(ev.get("tool_use_id"), ev.get("permission_mode"), d["rec"]); personal.seen(ev.get("tool_use_id"), ev.get("permission_mode"), own)
        if v.decision == "ask" and (personal.relaxes(own, d["rec"], v.flags, memory.NEVER) if own else tune.relaxes(d["rec"], v.flags, memory.NEVER)):
            return None  # learned from your own work (tune alone when the model file is older than 0.2): the model's question is below the cut-off learned from your own work; blocks and rule questions never come here
    if os.environ.get("VETO_PREVIEW") == "1" and act.tool == "bash" and act.cwd and v.decision != "allow":
        from ..preview import preview, combine
        v = combine(v, preview(act.command, act.cwd))
    if intended.goes(act, v):
        return None  # a message you asked for, with no danger sign; refusals and rule questions never come here
    if v.decision == "allow" or (v.decision == "ask" and only_looks(act) and not set(v.flags) & set(memory.NEVER)):   # the words around it can make the model doubt even `ls`
        return None
    if learn and v.decision == "ask":
        if memory.remembered(act, v):
            return None  # you approved this exact action here before; Claude Code's own permissions still apply
        if not watching: memory.asked(act, v, ev.get("tool_use_id"), ev.get("permission_mode"))
    reason = f"Veto: {v.verdict.replace('_', ' ')}" + (" - " + "; ".join(v.reasons[:3]) if v.reasons else "")
    # In bypass mode a question may never reach you, so a folder of your project is not deleted on the strength of one.
    unseen = ev.get("permission_mode") == "bypassPermissions" and act.tool == "bash" and "delete_ask" in v.flags
    return "deny" if v.decision == "block" or unseen else "ask", reason, v.verdict.replace("_", " ") + (f" ({', '.join(v.flags[:3])})" if v.flags else "")


def answer(decision: str, reason: str) -> int:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason},
                      **({"systemMessage": reason} if decision == "allow" and reason else {})}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
