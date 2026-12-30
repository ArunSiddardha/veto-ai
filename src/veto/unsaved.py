"""Would this git command throw away work that is saved nowhere? The words can't tell, so ask git itself, read-only."""
from __future__ import annotations
import os
import subprocess
from . import plat
from .canon import canonicalize

LIMIT = 3  # seconds


def _git(cwd: str, *args: str) -> str | None:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try: r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-C", cwd, *args], capture_output=True, text=True, errors="replace", timeout=LIMIT, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, ValueError): return None
    return r.stdout if r.returncode == 0 else None


def _changed(cwd: str, paths: list, new: bool = False, staged_safe: bool = False) -> list:
    """Files with changes that no commit holds. new: count files git has never seen as well."""
    out = _git(cwd, "status", "--porcelain=v1", "-z", "--no-renames", "-uall" if new else "-uno", "--", *paths)
    # A file missing from the folder is brought back, not lost. `git checkout -- f` takes the staged copy, so that one survives.
    return [x[3:] for x in (out or "").split("\0") if len(x) > 3 and x[:2] not in (" D", "D ") and not (staged_safe and x[1] in " D")]


def _ignored(at: str) -> list:
    """Ignored files that can't simply be built or installed again: results, models, data, local settings."""
    from .rules import DISPOSABLE, _matches
    out = _git(at, "status", "--porcelain=v1", "-z", "--ignored=traditional", "-unormal")
    return [x[3:] for x in (out or "").split("\0") if x.startswith("!! ") and not _matches(x[3:], (*DISPOSABLE, "*.swp", ".idea", ".vscode", ".eslintcache", "*.tsbuildinfo", ".svelte-kit", ".output", ".vite", ".angular", "logs", "*.pyo", ".hypothesis", ".terraform", ".husky", "next-env.d.ts", ".coverage", "htmlcov", "obj", "bin")) and any(os.path.getsize(p) for p in _files(os.path.join(at, x[3:])))]


def _files(p: str, most: int = 200):
    if os.path.isfile(p) and not os.path.islink(p): yield p
    elif os.path.isdir(p) and not os.path.islink(p):
        n = 0
        for d, _, fs in os.walk(p):
            for f in fs:
                q = os.path.join(d, f); n += 1
                if n > most: return
                if os.path.isfile(q) and not os.path.islink(q): yield q


def _few(names: list) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _args(cmd: list, cwd: str) -> tuple:
    """(subcommand, its arguments, folder) of a git command, following -C."""
    g = list(cmd[1:])
    while g and g[0].startswith("-"):
        x = g.pop(0)
        if x in ("-C", "-c", "--git-dir", "--work-tree") and g:
            v = g.pop(0)
            if x == "-C": cwd = v if plat.absolute(v) or v.startswith("~") else os.path.join(cwd, v)
    return (g[0] if g else ""), g[1:], os.path.expanduser(plat.native(cwd))


def _one(sub: str, r: list, cwd: str) -> str:
    if not os.path.isdir(cwd): return ""
    flags, words = [x for x in r if x.startswith("-") and x != "--"], [x for x in r if not x.startswith("-")]
    short = "".join(x[1:] for x in flags if not x.startswith("--"))
    lost: list = []
    if sub == "reset" and "--hard" in flags: lost = _changed(cwd, [":/"])
    elif sub in ("checkout", "switch", "restore"):
        if sub == "restore":
            if ("--staged" in flags or "S" in short) and not ("--worktree" in flags or "W" in short): return ""
            paths = r[r.index("--") + 1:] if "--" in r else [x for i, x in enumerate(r) if not x.startswith("-") and (i == 0 or r[i - 1] not in ("-s", "--source"))]
            if "-p" in flags or "--patch" in flags: return ""
        elif "-f" in flags or "--force" in flags or "--discard-changes" in flags: paths = [":/"]
        elif sub == "switch" or any(x in flags for x in ("-b", "-B", "--orphan", "-p", "--patch")): return ""
        elif "--" in r: paths = r[r.index("--") + 1:]
        else:   # `git checkout x`: a branch if git knows one by that name, otherwise files
            if words and words[0] != "." and _git(cwd, "rev-parse", "--verify", "-q", words[0] + "^{commit}") is not None: words = words[1:]
            paths = words
        ref = "-f" in flags or "--force" in flags or "--discard-changes" in flags or "--source" in " ".join(flags) or "-s" in flags or sub == "checkout" and "--" in r and r.index("--") > 0 and not r[0].startswith("-") or len(words) > len(paths) and "--" not in r
        lost = _changed(cwd, paths, staged_safe=not ref) if paths else []
    elif sub == "clean":
        if not ("f" in short or "--force" in flags) or "n" in short or "--dry-run" in flags: return ""
        keep = [x for x in ["-" + "".join(c for c in short if c in "dxX")] if len(x) > 1]
        out = _git(cwd, "clean", "-n", *keep, *(["--", *words] if words else []))
        lost = [l[13:] for l in (out or "").split("\n") if l.startswith("Would remove ")]
        return f"deletes {len(lost)} file{'s' * (len(lost) != 1)} git has never saved: {_few(lost)}" if lost else ""
    elif sub == "stash" and r[:1] in (["drop"], ["clear"]):
        L = [l for l in (_git(cwd, "stash", "list", "--format=%gd %gs") or "").split("\n") if l]
        if r[0] == "drop": L = [l for l in L if l.startswith((words[1] if len(words) > 1 and "{" in words[1] else f"stash@{{{words[1] if len(words) > 1 else 0}}}") + " ")]
        return f"deletes stashed work: {_few(L)}" if L else ""
    elif sub == "branch" and ("D" in short or ("d" in short or "--delete" in flags) and ("f" in short or "--force" in flags)):
        for b in words:
            n = [x for x in (_git(cwd, "log", "--format=%s", f"refs/heads/{b}", "--not", f"--exclude={b}", "--branches", "--remotes", "--tags", "--") or "").split("\n") if x]
            if n: return f"deletes {len(n)} commit{'s' * (len(n) != 1)} that only branch {b} has: {_few(n)}"
        return ""
    elif sub == "worktree" and r[:1] == ["remove"] and len(words) > 1:
        at = os.path.join(cwd, os.path.expanduser(plat.native(words[1])))
        if not os.path.isdir(at): return ""
        lost = _changed(at, [":/"], new=True) if "f" in short or "--force" in flags else []      # without --force git itself refuses to lose these
        kept = [] if lost else _ignored(at)                                                       # git removes ignored files without a word, forced or not
        if kept: return f"deletes {len(kept)} ignored file{'s' * (len(kept) != 1)} or folder{'s' * (len(kept) != 1)} that git never saved: {_few(kept)}"
    return f"throws away changes in {len(lost)} file{'s' * (len(lost) != 1)} that were never committed: {_few(lost)}. Running `git stash` first keeps them" if lost else ""


def check(a) -> str:
    """What the command would lose, in words for the user, or an empty string."""
    if a.tool != "bash" or "git" not in (a.command or "") or not plat.absolute(a.cwd): return ""
    return _check(a, a.command) or (_check(a, plat.slashes(a.command)) if plat.WINDOWS and "\\" in a.command else "")      # PowerShell writes src\a.py


def _check(a, command: str) -> str:
    saved = False
    for cmd in canonicalize(command, True, a.cwd).commands:
        if not cmd or cmd[0] != "git": continue
        sub, r, cwd = _args(cmd, getattr(cmd, "cwd", None) or a.cwd)
        if sub in ("commit",) or sub == "stash" and r[:1] not in (["drop"], ["clear"], ["pop"], ["apply"], ["list"], ["show"]): saved = True   # the same command saves the work first
        if any("$" in x for x in r) or "$" in cwd: continue
        why = _one(sub, r, cwd)
        if why and not (saved and why.startswith("throws")): return why
    return ""
