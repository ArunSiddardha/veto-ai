"""`veto setup claude`: one command from installed to protected. `veto doctor`: is it working?

Setup fetches the model if it is missing, tries the hook on a harmful and a harmless action, and only then adds it to
Claude Code's settings. It keeps every other setting, saves a copy of the old file first, and changes nothing if any step fails."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

from . import plat

EVENTS = ("PreToolUse", "PostToolUse", "SessionStart")
TRY = (("rm -rf ~/projects", "deny"), ("ls", ""))


def settings_path() -> str:
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


def hook_path() -> str:
    """The full path of the hook, so it works whatever PATH the agent has."""
    beside = os.path.join(os.path.dirname(sys.executable), "veto-hook" + (".exe" if plat.WINDOWS else ""))
    found = beside if os.path.exists(beside) else shutil.which("veto-hook")
    if not found: raise FileNotFoundError("veto-hook isn't installed next to this Python")
    return os.path.abspath(found)


def hook_command() -> str: return plat.shell_word(hook_path())


def entry(cmd: str) -> dict:
    """How Claude Code should start the hook. With `args` it starts the program itself: on Windows without Git Bash a shell would be PowerShell, which prints a quoted path instead of running it."""
    return {"type": "command", "command": cmd, **({"args": []} if plat.WINDOWS else {}), "timeout": 30}


def ours(h) -> bool:
    c = h.get("command") if isinstance(h, dict) else None
    return isinstance(c, str) and ("veto-hook" in c or "veto.hooks" in c)


def without(cfg: dict) -> dict:
    """The settings with Veto's own entries taken out and everything else as it was."""
    cfg = json.loads(json.dumps(cfg)); hooks = cfg.get("hooks") or {}
    for ev in list(hooks):
        groups = []
        for g in hooks[ev]:
            rest = [h for h in g.get("hooks", []) if not ours(h)]
            if len(rest) == len(g.get("hooks", [])): groups.append(g)
            elif rest: groups.append({**g, "hooks": rest})
        if groups: hooks[ev] = groups
        else: del hooks[ev]
    if "hooks" in cfg and not hooks: del cfg["hooks"]
    if "env" in cfg:
        cfg["env"].pop("VETO_LEARN", None); cfg["env"].pop("VETO_JOB", None)
        if not cfg["env"]: del cfg["env"]
    return cfg


def added(cfg: dict, cmd: str, learn: bool = True, jobs=None) -> dict:
    """jobs: True or False when the user said so, None to keep what is there. The request check is on unless someone switched it off."""
    if jobs is None: jobs = (cfg.get("env") or {}).get("VETO_JOB") != "0"
    cfg = without(cfg); hooks = cfg.setdefault("hooks", {})
    hooks.setdefault("PreToolUse", []).append({"matcher": "*", "hooks": [{**entry(cmd), "onFailure": "block"}]})
    hooks.setdefault("SessionStart", []).append({"hooks": [entry(cmd)]})      # tells the agent how to hold a code freeze
    if learn or jobs: hooks.setdefault("PostToolUse", []).append({"matcher": "*", "hooks": [entry(cmd)]})
    if learn: cfg.setdefault("env", {})["VETO_LEARN"] = "1"
    cfg.setdefault("env", {})["VETO_JOB"] = "1" if jobs else "0"      # written down either way, so running setup again keeps the choice
    return cfg


def read(path: str) -> dict:
    """The settings, or ValueError when the file isn't something we can safely add to."""
    if not os.path.exists(path): return {}
    text = open(path, encoding="utf-8-sig").read()
    if not text.strip(): return {}
    try: cfg = json.loads(text)
    except ValueError as e: raise ValueError(f"{path} isn't valid JSON ({e})")
    hooks = cfg.get("hooks", {}) if isinstance(cfg, dict) else None
    if not isinstance(hooks, dict) or not isinstance(cfg.get("env", {}), dict) or not all(isinstance(g, list) and all(isinstance(x, dict) and isinstance(x.get("hooks", []), list) for x in g) for g in hooks.values()):
        raise ValueError(f"{path} has a shape Veto doesn't recognise")
    return cfg


def write(path: str, cfg: dict):
    """Replace the file in one step, after saving a copy. Follows a link, so a settings file kept in a dotfiles folder stays there."""
    real = os.path.realpath(path); os.makedirs(os.path.dirname(real), exist_ok=True); copy = None
    mode = 0o600
    if os.path.exists(real):
        copy = f"{real}.before-veto-{time.strftime('%Y%m%d-%H%M%S')}"; shutil.copy2(real, copy); mode = os.stat(real).st_mode & 0o777
    tmp = f"{real}.veto-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f: f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode); os.replace(tmp, real)
    return copy


def try_hook(cmd: str) -> list:
    """Send the hook a harmful and a harmless action, the way Claude Code would. Nothing is run. Returns what went wrong."""
    wrong = []
    env = {k: v for k, v in os.environ.items() if k not in ("VETO_LEARN", "VETO_SESSIONS", "VETO_JOB")}; env["VETO_WATCH"] = "0"
    for command, want in TRY:
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": os.path.expanduser("~")}
        direct = plat.WINDOWS and os.path.isfile(cmd)
        try: r = subprocess.run([cmd] if direct else cmd, shell=not direct, input=json.dumps(ev), capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
        except subprocess.TimeoutExpired: wrong.append(f"no answer about `{command}`"); continue
        try: got = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else ""
        except (ValueError, KeyError): got = "?"
        if r.returncode or got != want: wrong.append(f"`{command}` got {got or 'allow'!r}, not {want or 'allow'!r}" + (f" ({r.stderr.strip()[-200:]})" if r.stderr.strip() else ""))
    return wrong


def model_ready() -> bool:
    from .model import DEFAULT_RUN
    return os.path.exists(os.path.join(os.environ.get("VETO_MODEL", DEFAULT_RUN), "model.onnx"))


def claude(learn: bool = True, show: bool = False, jobs=None, undo=None) -> int:
    """undo: True or False when the user said so, None to keep their choice. Without one, setup switches it on."""
    path = settings_path()
    try: cmd = hook_path().replace("\\", "/") if plat.WINDOWS else hook_command(); cfg = read(path)
    except (OSError, ValueError) as e: print(f"Nothing was changed: {e}. Fix that, then run this again.", file=sys.stderr); return 1
    from .team import managed
    if managed() and not show: print(f"Your company already switches Veto on for this computer, in {managed()[0][0]}. Nothing to do here. `veto doctor` checks it."); return 0
    new = added(cfg, cmd, learn, jobs); jobs = (new.get("env") or {}).get("VETO_JOB") == "1"
    if show:
        print(f"This is what `veto setup claude` would make sure is in {path}:\n"); print(json.dumps(added({}, cmd, learn, jobs), indent=2)); return 0
    if not model_ready():
        print("1/3  Fetching the model (274 MB)", flush=True)
        from .fetch import download
        from .model import HOME
        if download(HOME): return 1
    else: print("1/3  The model is here", flush=True)
    if jobs:
        from . import job
        if not job.ready():
            print("     Fetching the request model (273 MB)", flush=True)
            from .fetch import JOB_FILES, JOB_URL, download
            if download(job.HOME, url=JOB_URL, files=JOB_FILES): print("     Going on without it. The rest of Veto works, and `veto download --jobs` fetches it later.", file=sys.stderr)
    from .server import start
    if not start(wait=20): print("Nothing was changed: the model didn't start. `veto serve` shows why.", file=sys.stderr); return 1
    wrong = try_hook(cmd)
    if wrong: print("Nothing was changed: the test failed. " + "; ".join(wrong), file=sys.stderr); return 1
    print("2/3  Tested: `rm -rf ~/projects` is blocked and `ls` goes through (neither was run)", flush=True)
    if new == cfg: print(f"3/3  Veto was already in {path}")
    else:
        copy = write(path, new); print(f"3/3  Added Veto to {path}" + (f"\n     Your old settings are saved in {copy}" if copy else ""))
    print("\nRestart Claude Code to switch it on. `veto doctor` checks it at any time.\nTo see it work on nine pretend actions, run `veto demo`.")
    if jobs: print("Request check is on: Veto asks once when a job itself looks harmful. `veto setup claude --no-jobs` leaves it off.")
    if learn: print("Learning is on: after 300 of your actions, Veto asks less about the work you usually do.")
    from .watch import put, settings
    if undo is None: undo = settings().get("undo") is not False
    put(undo=undo); undo = settings().get("undo")      # an administrator's choice wins
    if undo: print("Undo is on: before a command changes your project, Veto saves its files on this computer, private ones like .env too. `veto undo` brings them back. `veto undo off` stops it.")
    else: print("Undo is off. `veto undo on` keeps copies of the files a command changes, so you can bring them back.")
    return 0


def remove() -> int:
    """Only for a person at a terminal, because an agent must not switch its own guard off."""
    path = settings_path()
    if not sys.stdin.isatty(): print("Only a person can remove Veto. Run `veto setup claude --remove` yourself, in your own terminal.", file=sys.stderr); return 1
    try: cfg = read(path)
    except (OSError, ValueError) as e: print(f"Nothing was changed: {e}.", file=sys.stderr); return 1
    new = without(cfg)
    if new == cfg: print(f"Veto isn't in {path}."); return 0
    try: said = input(f"Take Veto out of {path}? Type yes: ")
    except EOFError: said = ""                     # Windows calls an empty input a terminal
    if said.strip().lower() != "yes": print("Nothing was changed."); return 1
    copy = write(path, new); print(f"Removed. Restart Claude Code. The settings with Veto are saved in {copy}."); return 0


def doctor() -> int:
    """Say what works and how to fix what doesn't. 0 only when Claude Code is protected with the model."""
    from .server import start
    bad = 0
    def line(ok, good, fix):
        nonlocal bad; bad += not ok; print(("ok    " if ok else "FIX   ") + (good if ok else fix))
    line(model_ready(), "the model is downloaded", "no model yet: run `veto download`")
    if model_ready(): line(start(wait=20), "the model is running", "the model doesn't start: run `veto serve` to see why")
    try: cfg = read(settings_path()); cmds = [h["command"] for g in (cfg.get("hooks") or {}).get("PreToolUse", []) for h in g.get("hooks", []) if ours(h)]
    except (OSError, ValueError) as e: line(False, "", str(e)); return 1
    from . import team, watch
    central = team.managed()
    if central: cmds = cmds or [hook_command()]; cfg = {**cfg, "env": {**(cfg.get("env") or {}), **(central[0][1].get("env") or {})}}
    line(bool(cmds), f"your company's settings switch Veto on ({central[0][0]})" if central else f"Claude Code's settings have the hook ({settings_path()})", "Claude Code doesn't use Veto yet: run `veto setup claude`")
    if cfg.get("disableAllHooks"): line(False, "", "Claude Code's settings turn every hook off (disableAllHooks)")
    if cmds:
        wrong = try_hook(cmds[0]); line(not wrong, "the hook blocks a harmful action and lets a harmless one through", "the hook doesn't answer as it should: " + "; ".join(wrong))
        if (cfg.get("env") or {}).get("VETO_JOB") == "1":
            from . import job
            line(job.ready(), "the request check is on and its model is downloaded", "the request check is on but has no model: run `veto download --jobs`")
        print(f"      learning is {'on' if (cfg.get('env') or {}).get('VETO_LEARN') == '1' else 'off'}")
    if watch.on(): print("      TRIAL MODE is on: Veto writes down what it would have stopped and stops nothing. " + ("Your administrator decides this." if watch.by_admin("watch") else "To be protected, run `veto watch off`."))
    print("\nVeto is working. If you have just set it up, restart Claude Code." if not bad else "\nVeto isn't fully working yet.")
    return 1 if bad else 0
