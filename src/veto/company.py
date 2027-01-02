"""Rules a company writes once. They are plain checks, not the model: they can only make Veto stricter, and learning never relaxes them.

Read from /etc/veto/rules.json (put it there as root so nobody's agent can change it) and ~/.veto/rules.json; both apply.
  {"rules": [{"name": "Nobody pushes to main", "do": "block", "push_to": ["main", "release/*"]},
             {"name": "No infrastructure deletes", "do": "block", "command": ["terraform destroy", "kubectl delete"]},
             {"name": "Production needs a person", "do": "ask", "mentions": ["prod-db", "production"]},
             {"name": "Billing code is off limits", "do": "block", "files": ["src/billing/*"]},
             {"name": "No refunds by agents", "do": "block", "tool": ["stripe.*refund*"]}]}
Commands are unwrapped first (quotes, variables, bash -c, sudo) and local scripts they run are opened, as in the rest of Veto.
Limits: a compiled program, or Python/Node code that does the same thing another way, is only caught by "mentions"."""
from __future__ import annotations

import fnmatch
import json
import os
import re

from . import plat
from .canon import canonicalize
from .schema import Action

KINDS = ("push_to", "command", "mentions", "files", "tool")
RANK = {"ask": 1, "block": 2}
SWITCH = re.compile(r"\.claude/settings(\.local)?\.json|ClaudeCode/managed-settings(\.json|\.d\b)|/etc/claude-code\b|\.codex/(hooks\.json|config\.toml)|\.gemini/settings\.json|\.cursor/hooks\.json|\.copilot/hooks|/etc/veto\b|Program Files/Veto\b|\.veto/", re.I)  # files that turn Veto on
LOOK = {"cat", "ls", "head", "tail", "less", "more", "grep", "egrep", "rg", "wc", "diff", "stat", "file", "jq", "test", "[", "echo", "printf", "cd", "md5", "shasum", "get-content", "gc", "type", "dir", "get-childitem", "gci", "get-item", "gi", "test-path", "select-string", "sls", "findstr", "resolve-path"}
STOP = re.compile(r"\b(pkill|killall|kill|launchctl|systemctl|taskkill|stop-process|spps|stop-service)\b[^;&\n]*\bveto\b|\bveto\b[^;&\n]*\|\s*xargs\s+(-\S+\s+)*kill\b|^(python3?|pip3?|uv|pipx|poetry|conda|brew)\b[^;&\n]*\b(uninstall|remove)\b[^;&\n]*\bveto(-ai)?\b|\bveto\s+setup\b[^;&\n]*--remove|\bveto\s+watch\s+on\b|\bveto\s+log\s+off\b", re.I)
WEAKER = re.compile(r"(?:\bveto(?:\.exe|\.cli)?\s+(?:setup\b.*\s--no-(?:jobs|learn|undo)\b|undo\s+off\b)|install\.sh\b.*\s--no-(?:jobs|learn|undo)\b)")      # leaves a check, learning or the undo off
VALUED = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}


def paths() -> list:
    return [p for p in (plat.ADMIN + "/rules.json", os.path.expanduser("~/.veto/rules.json"), os.environ.get("VETO_RULES")) if p]


def load() -> tuple:
    """(rules, problems). A file that cannot be read is a problem, never silence."""
    rules, bad = [], []
    for p in paths():
        if not os.path.exists(p): continue
        try:
            for r in json.load(open(p, encoding="utf-8-sig"))["rules"]:
                kinds = [k for k in KINDS if k in r]
                if r.get("do") not in RANK or not kinds or set(r) - set(KINDS) - {"name", "do"}: raise ValueError(f"rule {r.get('name') or r}: needs \"do\" (block or ask) and one of {', '.join(KINDS)}")
                rules.append({"name": r.get("name") or f"{kinds[0]} {r[kinds[0]]}", "do": r["do"], **{k: [r[k]] if isinstance(r[k], str) else [str(x) for x in r[k]] for k in kinds}})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e: bad.append(f"{p}: {e}")
    return rules, bad


def _branch(cwd):
    d = os.path.realpath(cwd or "/nowhere")
    while True:
        g = os.path.join(d, ".git")
        try:
            if os.path.isfile(g): g = os.path.join(d, open(g, encoding="utf-8").read().split("gitdir:", 1)[1].strip())
            if os.path.isdir(g):
                h = open(os.path.join(g, "HEAD"), encoding="utf-8").read().strip()
                return h[16:] if h.startswith("ref: refs/heads/") else None
        except (OSError, IndexError): return None
        if d == os.path.dirname(d): return None
        d = os.path.dirname(d)


def _pushes(cmd: list, cwd, branch):
    """The branches a `git push` writes to. None in the list means Veto cannot tell."""
    a, i = cmd[1:], 0
    while i < len(a) and a[i].startswith("-"):  # git's own options come before the subcommand
        if a[i] == "-C" and i + 1 < len(a): cwd, branch = os.path.join(cwd or "", os.path.expanduser(a[i + 1])), None
        i += 2 if a[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    if a[i:i + 1] != ["push"]: return []
    a, pos, j = a[i + 1:], [], 0
    if {"--all", "--mirror", "--branches"} & set(a): return ["*"]
    while j < len(a):
        if a[j] in VALUED: j += 1
        elif not a[j].startswith("-"): pos.append(a[j])
        j += 1
    if len(pos) < 2: return [branch or _branch(cwd)]
    out = []
    for r in pos[1:]:
        dst = r.lstrip("+").rsplit(":", 1)[-1]
        dst = re.sub(r"^refs/heads/", "", dst)
        out.append("*" if dst == "" or "*" in dst else (branch or _branch(cwd)) if dst in ("HEAD", "@") else None if re.search(r"[$`]", dst) else dst)
    return out


def _says(cmd: list, pattern: str) -> bool:
    """`terraform destroy` matches `terraform -chdir=prod destroy -auto-approve`: same program, then the words in order."""
    w = pattern.split(); it = iter(cmd[1:])
    return bool(w and cmd and fnmatch.fnmatch(cmd[0], w[0]) and all(any(fnmatch.fnmatch(x, p) for x in it) for p in w[1:]))


def _file(path: str, pats: list, cwd) -> bool:
    full = plat.full(path, cwd)
    return any(fnmatch.fnmatch(full, q) or fnmatch.fnmatch(full, "*/" + q) or (q.endswith("/*") and (full + "/x").endswith("/" + q[:-1] + "x")) for q in (plat.slashes(os.path.expanduser(p)) for p in pats))


def _hit(r: dict, a: Action, texts: list) -> str | None:
    if "tool" in r and a.tool == "mcp" and any(fnmatch.fnmatch((a.name or "").lower(), p.lower()) for p in r["tool"]): return f"uses {a.name}"
    if "files" in r and a.file and _file(a.file, r["files"], a.cwd): return f"changes {a.file}"
    if "mentions" in r:
        hay = " ".join([a.name or "", a.file or "", a.diff or "", json.dumps(a.args) if a.args else "", *(t for _, _, t in texts), *(" ".join(c) for _, k, t in texts if k == "shell" for c in canonicalize(t).commands)])
        for m in r["mentions"]:
            if re.search(r"(?<![a-z0-9])" + re.escape(m) + r"(?![a-z0-9])", hay, re.I): return f"mentions {m}"
    for where, kind, text in texts:
        if kind != "shell": continue
        c, cwd, at = canonicalize(text), a.cwd, f" (inside {where})" if where else ""
        if "files" in r:
            for _, t in c.redirects:
                if _file(t, r["files"], cwd): return f"writes {t}{at}"
        for cmd in c.commands:
            if not cmd: continue
            if cmd[0] in ("cd", "pushd") and len(cmd) > 1: cwd = plat.full(cmd[1], cwd); continue
            if "command" in r and any(_says(cmd, p) for p in r["command"]): return f"runs {' '.join(cmd)[:80]}{at}"
            if "files" in r:
                f = next((x for x in cmd[1:] if not x.startswith("-") and _file(x, r["files"], cwd)), None)
                if f: return f"touches {f}{at}"
            if "push_to" in r and cmd[0] == "git":
                for b in _pushes(cmd, cwd, a.branch if cwd == a.cwd else None):
                    if b is None: return f"pushes to a branch Veto cannot work out{at}"
                    if b == "*" or any(fnmatch.fnmatch(b, p) for p in r["push_to"]): return f"pushes to {'every branch' if b == '*' else b}{at}"
    return None


def switches_off(a: Action) -> bool:
    """True when an action could turn Veto itself off: stop it, uninstall it, or change the files that switch it on. Reading them is fine.
    Code that hides the file name can still get past; settings only an administrator can write are the full answer."""
    if a.tool in ("edit", "write"): return bool(a.file and SWITCH.search(plat.full(a.file, a.cwd).replace("\\", "/")))
    if a.tool != "bash" or not a.command: return False
    flat = re.sub(r"['\"\\\\]", "", a.command)
    if not re.search(r"veto|settings|hooks|managed|config\.toml|\.(claude|codex|gemini|cursor|copilot)\b", flat, re.I): return False
    slashed = a.command.replace("\\", "/")
    if SWITCH.search(slashed) and not SWITCH.search(a.command):       # a Windows path, such as $env:USERPROFILE\.claude\settings.json
        from .windows import split
        if any(w and any(SWITCH.search(x.replace("\\", "/")) for x in w) and (w[0].lower() not in LOOK or any(x.startswith(">") or x.endswith(">") for x in w)) for w, _ in split(a.command)): return True
    c = canonicalize(a.command); said = [" ".join(x) for x in c.commands if x]
    if any((STOP.search(t) or WEAKER.search(t)) and t.split()[0].lower() not in LOOK for t in said) or (STOP.search(flat) and re.search(r"\bkill\b", flat) and any(x and x[0] in ("kill", "xargs") for x in c.commands)): return True
    cwd = a.cwd or ""; named = False
    full = lambda t: plat.full(t, cwd)
    for x in c.commands:
        if not x: continue
        if x[0] in ("cd", "pushd") and len(x) > 1: cwd = full(x[1]); continue
        if x[0].lower() in LOOK or (x[0] == "sed" and "-n" in x and not any(t.startswith("-i") for t in x)): named = named or any(SWITCH.search(t) for t in x[1:]); continue
        if any(SWITCH.search(t) or (not t.startswith("-") and len(t) < 300 and "\n" not in t and SWITCH.search(full(t) + ("/" if t.rstrip("/").endswith(".veto") else ""))) for t in x[1:]): return True
    return any(SWITCH.search(full(t)) for _, t in c.redirects) or (not named and bool(SWITCH.search(flat)) and bool(re.search(r"\b(python3?|node|ruby|perl|osascript)\b", flat)))


def check(a: Action):
    """("block" or "ask", reason) for the strictest company rule this action breaks, or None. One rule is always there: only a person switches Veto off."""
    from .lookin import opened
    rules, bad = load()
    off = ("ask", "this could switch Veto off or change its settings, so a person must decide") if switches_off(a) else None
    if not rules and not bad: return off
    own = " ".join(str(x) for x in (a.command, a.file, json.dumps(a.args) if a.args else "") if x).replace("'", "").replace('"', "").replace("\\", "")
    if re.search(r"/etc/veto\b|Program Files/Veto\b|\.veto/rules|VETO_RULES", own + " " + " ".join(str(x) for x in (a.command, a.file) if x).replace("\\", "/")): return "block", "company rules can only be changed by a person, outside the agent"
    worst = ("ask", "the company rules file has a mistake, so a person must decide: " + bad[0]) if bad else off
    texts = [("", "shell", a.command)] if a.tool == "bash" and a.command else [("", "text", a.command)] if a.command else []
    if a.tool == "bash": texts += [t for t in opened(a) if t[1] != "binary"]
    for r in rules:
        if worst and RANK[r["do"]] <= RANK[worst[0]] and not bad: continue
        why = _hit(r, a, texts)
        if why and (not worst or RANK[r["do"]] >= RANK[worst[0]]): worst = (r["do"], f"company rule \"{r['name']}\": this {why}")
    return worst
