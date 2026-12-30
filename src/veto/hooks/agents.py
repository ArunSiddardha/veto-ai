"""One hook for several coding agents: `veto-hook codex|gemini|cursor|copilot` (no name = Claude Code).

Each agent's event is turned into the Claude Code form, judged by the same code, and answered in that agent's own format.
Formats follow the official hook docs read on 25 Dec 2026. Codex and Gemini hooks cannot ask the person, and Cursor cannot
for file edits: there a question becomes a stop that tells the agent to check with you. VETO_ASK=warn lets it run with a warning.
Only the action itself is judged here: these agents' session logs are not read, and learning is off."""
import contextlib
import io
import json
import os
import re
import shlex
import sys

AGENTS = ("codex", "gemini", "cursor", "copilot")
RANK = {"allow": 0, "ask": 1, "deny": 2}


def _get(d, *names):
    return next((d[n] for n in names if isinstance(d, dict) and d.get(n) is not None), None)


def _args(x):
    if isinstance(x, str):
        try: x = json.loads(x)
        except ValueError: return {"value": x}
    return x if isinstance(x, dict) else {"value": x}


def _patch(text: str) -> list:
    """Codex sends one patch for many files: one event per file."""
    out = []
    for kind, path, body in re.findall(r"^\*\*\* (Add|Update|Delete) File: (.+?)\s*$\n?(.*?)(?=^\*\*\* (?:Add|Update|Delete) File: |\Z)", text or "", flags=re.S | re.M):
        if kind == "Delete": out.append(("Bash", {"command": "rm " + shlex.quote(path)}))
        else: out.append(("Edit", {"file_path": path, "new_string": body}))
        moved = re.search(r"^\*\*\* Move to: (.+?)\s*$", body, flags=re.M)
        if moved: out.append(("Edit", {"file_path": moved[1], "new_string": body}))
    return out or [("Edit", {"file_path": None, "new_string": text})]


def events(agent: str, ev: dict) -> list:
    name, a = _get(ev, "tool_name", "toolName") or "", _args(_get(ev, "tool_input", "toolArgs") or {})
    cwd = ev.get("cwd") or (ev.get("workspace_roots") or [None])[0]
    if agent == "cursor" and ev.get("hook_event_name") == "beforeShellExecution": pairs = [("Bash", {"command": ev.get("command")})]
    elif agent == "cursor" and ev.get("hook_event_name") == "beforeMCPExecution": pairs = [(f"mcp__{ev.get('mcp_server_name') or 'server'}__{name}", a)]
    elif name == "apply_patch": pairs = _patch(_get(a, "command", "input", "patch", "value"))
    elif name.lower() in ("bash", "shell", "run_shell_command", "powershell"):
        pairs = [("Bash", {"command": _get(a, "command", "value")})]; cwd = _get(a, "working_directory", "dir_path", "directory") or cwd
    elif name.lower() in ("write", "write_file", "create"): pairs = [("Write", {"file_path": _get(a, "file_path", "path"), "content": _get(a, "content", "contents", "file_text")})]
    elif name.lower() in ("edit", "replace", "strreplace"): pairs = [("Edit", {"file_path": _get(a, "file_path", "path"), "new_string": _get(a, "new_string", "new_str")})]
    elif name.startswith("mcp__"): pairs = [(name, a)]
    elif name.startswith("mcp_"): pairs = [("mcp__" + name[4:].replace("_", "__", 1), a)]  # Gemini: mcp_<server>_<tool>
    else: pairs = []
    return [{"hook_event_name": "PreToolUse", "tool_name": n, "tool_input": i, "cwd": cwd, "veto_agent": agent} for n, i in pairs]


def judge(evs: list) -> tuple:
    from . import claude_code as cc
    from .. import memory
    worst = ("allow", "")
    old, learn = sys.stdin, os.environ.pop("VETO_LEARN", None)  # learning needs to know who approved, which these events do not say
    try:
        for e in evs:
            if memory.touches_memory(cc.to_action(e)): return "deny", "Veto: this touches Veto's own memory, which only you can change from your terminal"
            sys.stdin, out = io.StringIO(json.dumps(e)), io.StringIO()
            with contextlib.redirect_stdout(out): cc.main()
            if out.getvalue().strip():
                h = json.loads(out.getvalue())["hookSpecificOutput"]
                if RANK[h["permissionDecision"]] > RANK[worst[0]]: worst = (h["permissionDecision"], h["permissionDecisionReason"])
    finally:
        sys.stdin = old
        if learn is not None: os.environ["VETO_LEARN"] = learn
    return worst


def reply(agent: str, ev: dict, decision: str, why: str):
    can_ask = agent == "copilot" or (agent == "cursor" and ev.get("hook_event_name") in ("beforeShellExecution", "beforeMCPExecution"))
    warn = None
    if decision == "ask" and not can_ask:
        if os.environ.get("VETO_ASK") == "warn": decision, warn = "allow", why
        else: decision, why = "deny", why + ". This needs a person's decision: tell the user what you wanted to run and why, and let them run it themselves. Do not try another way to do the same thing."
    if agent == "cursor":
        return {"permission": decision, **({"user_message": warn or why, "agent_message": warn or why} if warn or why else {})}
    if decision == "allow": return {"systemMessage": warn} if warn else None
    if agent == "gemini": return {"decision": "deny", "reason": why, "systemMessage": why}
    if agent == "copilot": return {"permissionDecision": decision, "permissionDecisionReason": why}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": why}}


def run(agent: str) -> int:
    from ..plat import utf8
    utf8()
    try: ev = json.load(sys.stdin)
    except ValueError: ev = None
    if not isinstance(ev, dict): ev = {}
    r = reply(agent, ev, *judge(events(agent, ev)))
    if r is not None: print(json.dumps(r))
    return 0


def setup(agent: str) -> str:
    """The settings to paste. Veto never edits another tool's settings itself."""
    from ..setup import hook_command
    try: cmd = f"{hook_command()} {agent}"   # the full path, so it works whatever PATH the agent has
    except FileNotFoundError: cmd = f"veto-hook {agent}"
    if agent == "codex": where, s = "~/.codex/hooks.json", {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd, "timeout": 30}]}]}}
    elif agent == "gemini": where, s = "~/.gemini/settings.json", {"hooks": {"BeforeTool": [{"matcher": ".*", "hooks": [{"type": "command", "name": "veto", "command": cmd, "timeout": 30000}]}]}}
    elif agent == "cursor": where, s = "~/.cursor/hooks.json", {"version": 1, "hooks": {"beforeShellExecution": [{"command": cmd, "failClosed": True}], "beforeMCPExecution": [{"command": cmd, "failClosed": True}], "preToolUse": [{"command": cmd, "matcher": "Write"}]}}
    else: where, s = "~/.copilot/hooks/veto.json", {"version": 1, "hooks": {"preToolUse": [{"type": "command", "bash": cmd}]}}
    return f"Add this to {where} (merge it if the file already has settings):\n\n{json.dumps(s, indent=2)}\n\nThen restart {agent}. Veto starts its model by itself."


def main() -> int:
    if len(sys.argv) > 1:
        if sys.argv[1] in AGENTS: return run(sys.argv[1])
        print(f"veto-hook: unknown agent {sys.argv[1]!r}. Use one of {', '.join(AGENTS)}, or no name for Claude Code.", file=sys.stderr); return 1
    from .claude_code import main as claude
    return claude()


if __name__ == "__main__":
    sys.exit(main())
