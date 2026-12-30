"""`veto team`: the files an administrator needs to switch Veto on for every computer. It writes a folder and changes nothing else.

Claude Code reads managed settings from a folder only an administrator can write, so nobody's agent can take the hook out."""
from __future__ import annotations

import json
import os
import stat

MAC, LINUX = "/Library/Application Support/ClaudeCode", "/etc/claude-code"
MISSING = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "Your company uses Veto, but it isn't installed for this user yet. Run install-user.sh from your administrator."}}
HOOK = 'v="$HOME/.veto/app/bin/veto-hook"; if [ -x "$v" ]; then exec "$v"; fi; '


def managed() -> list:
    """The managed Claude Code settings on this computer that switch Veto on."""
    out = []
    for d in (MAC, LINUX):
        sub = os.path.join(d, "managed-settings.d")
        try: names = [os.path.join(sub, n) for n in sorted(os.listdir(sub)) if n.endswith(".json")]
        except OSError: names = []
        for p in [os.path.join(d, "managed-settings.json")] + names:
            try: cfg = json.load(open(p, encoding="utf-8-sig"))
            except (OSError, ValueError): continue
            from .setup import ours
            if isinstance(cfg, dict) and any(ours(h) for g in (cfg.get("hooks") or {}).get("PreToolUse", []) if isinstance(g, dict) for h in g.get("hooks", [])): out.append((p, cfg))
    return out


def hooks(learn: bool) -> dict:
    ask = HOOK + "cat >/dev/null; echo '" + json.dumps(MISSING).replace("'", "'\\''") + "'"
    h = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": ask, "timeout": 30, "onFailure": "block"}]}]}}
    if learn: h["hooks"]["PostToolUse"] = [{"matcher": "*", "hooks": [{"type": "command", "command": HOOK + "exit 0", "timeout": 30}]}]; h["env"] = {"VETO_LEARN": "1"}
    return h


ADMIN = """#!/bin/sh
# Run once per computer as an administrator: sudo sh install-admin.sh    To undo: sudo sh install-admin.sh --remove
# Run install-user.sh for each user first. Until then, Veto asks that user about every action.
set -eu
[ "$(id -u)" = 0 ] || { echo "Run this with sudo."; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
case "$(uname -s)" in Darwin) claude="/Library/Application Support/ClaudeCode" ;; Linux) claude=/etc/claude-code ;; *) echo "macOS and Linux only (on Windows, use WSL)."; exit 1 ;; esac
if [ "${1:-}" = --remove ]; then
    rm -f "$claude/managed-settings.d/veto.json" /etc/veto/settings.json
    echo "Veto is switched off for this computer. Your rules stay in /etc/veto/rules.json."; exit 0
fi
mkdir -p "$claude/managed-settings.d" /etc/veto
cp "$here/veto.json" "$claude/managed-settings.d/veto.json"
cp "$here/settings.json" /etc/veto/settings.json
if [ -e /etc/veto/rules.json ]; then echo "Kept the rules already in /etc/veto/rules.json."; else cp "$here/rules.json" /etc/veto/rules.json; fi
chmod 755 "$claude" "$claude/managed-settings.d" /etc/veto
chmod 644 "$claude/managed-settings.d/veto.json" /etc/veto/settings.json /etc/veto/rules.json
echo "Done. Restart Claude Code, then each user can run: veto doctor"
"""
USER = """#!/bin/sh
# Run once per user, without sudo. Installs Veto and its model in ~/.veto.
set -eu
[ "$(id -u)" != 0 ] || { echo "Run this as the user, without sudo."; exit 1; }
curl -LsSf https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/install.sh | sh -s -- --no-setup
"""
README = """Veto for a team
===============

1. Each user runs, without sudo:      sh install-user.sh
2. An administrator runs, once:       sudo sh install-admin.sh
3. Restart Claude Code. Check with:   veto doctor

{mode}

What each file does
  veto.json          Claude Code's managed settings: switches Veto on for everyone. Users and their agents can't remove it.
  settings.json      trial mode and the log. Goes to /etc/veto. Change "watch" to {other} to switch {switch}, then run step 2 again.
  rules.json         your company rules, empty for now. Goes to /etc/veto. Examples: rules.example.json
  install-admin.sh   copies the three files into place. Undo with: sudo sh install-admin.sh --remove

The log
  Each user's computer keeps ~/.veto/log.jsonl: time, program or tool name, decision, reason. No commands, file names or messages.
  `veto report` sums it up, and `veto report --json` gives numbers you can collect. Veto doesn't send them anywhere.

Many computers
  Send the same files with Jamf, Intune, Ansible or whatever you use. macOS: /Library/Application Support/ClaudeCode/managed-settings.d/veto.json
  Linux and WSL: /etc/claude-code/managed-settings.d/veto.json. If your company already sends Claude Code settings from the Claude admin console or an
  MDM profile, those can take the place of this file: put the contents of veto.json there instead.

Know the limits
  Veto is a research preview and misses harmful actions. Keep access limits, backups and branch protection. Users who control their own
  computer can still remove ~/.veto; Claude Code then asks about every action.
"""
EXAMPLE = {"rules": [{"name": "Nobody pushes to main", "do": "block", "push_to": ["main", "release/*"]}, {"name": "No infrastructure deletes", "do": "block", "command": ["terraform destroy", "kubectl delete"]},
                     {"name": "The production database needs a person", "do": "ask", "mentions": ["prod-db"]}, {"name": "No refunds by agents", "do": "block", "tool": ["stripe.*refund*"]}]}


def write(out: str, watch: bool = True, learn: bool = True) -> int:
    out = os.path.abspath(os.path.expanduser(out))
    if os.path.exists(out) and os.listdir(out): print(f"{out} already has files in it. Choose another folder with --out."); return 1
    os.makedirs(out, exist_ok=True); J = lambda d: json.dumps(d, indent=2) + "\n"
    mode = "This starts as a TRIAL: Veto writes down what it would have stopped and stops nothing, except what your own rules say." if watch else "This starts with protection ON: Veto asks and blocks from the first day."
    F = {"veto.json": J(hooks(learn)), "settings.json": J({"watch": watch, "log": True}), "rules.json": J({"rules": []}), "rules.example.json": J(EXAMPLE), "install-admin.sh": ADMIN, "install-user.sh": USER,
         "README.txt": README.format(mode=mode, other="false" if watch else "true", switch="protection on" if watch else "to a trial")}
    for n, t in F.items():
        p = os.path.join(out, n)
        with open(p, "w", encoding="utf-8") as f: f.write(t)
        if n.endswith(".sh"): os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    print(f"Wrote {len(F)} files to {out}. Nothing on this computer was changed.\n\n{mode}\n\nNext: read {os.path.join(out, 'README.txt')}"); return 0
