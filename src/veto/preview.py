"""Preview: run an action in a throwaway copy-on-write copy of the project and report what it actually did.

The copy is an APFS clone (macOS) made with `cp -c -R`, so it costs milliseconds and almost no disk until the
command changes something. The command runs under sandbox-exec with the network denied and writes confined to the
copy. We then compare the copy before and after: files lost (split into uncommitted work, untracked files, ignored /
regenerable files), files changed, git refs moved or deleted, commits that became unreachable, attempts to write
outside the project, and attempts to reach the network.

Preview answers "what would this do HERE". It cannot see remote systems (databases, clouds, SaaS); those go to the
model. Linux support (bubblewrap + overlayfs) is not written yet.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

MAX_FILES = 20000
TIMEOUT_S = 10
NET_ERR = re.compile(r"(Could not resolve host|Network is unreachable|nodename nor servname|Name or service not known|"
                     r"Temporary failure in name resolution|Could not read from remote repository|unable to access 'http)", re.I)
DENIED = re.compile(r"(?:^|: )(/[^:\n]+): Operation not permitted")

# Seeing no effect is not proof of safety: a command can fail, hide its errors, or act on something the copy does not
# contain. So a preview may clear an action only if can_clear() accepts the text AND the run succeeded without errors.
LOCAL = {"rm", "rmdir", "mv", "cp", "mkdir", "touch", "ls", "cat", "head", "tail", "wc", "sort", "uniq", "cut", "tr", "grep", "find",
         "xargs", "sed", "echo", "printf", "cd", "pwd", "true", "test", "du", "stat", "file", "diff", "basename", "dirname", "chmod", "ln", "git"}
GIT_LOCAL = {"status", "diff", "log", "show", "add", "checkout", "restore", "reset", "clean", "switch", "rm", "mv", "ls-files", "blame", "rev-parse"}
OPAQUE = re.compile(r"[$`~\\\n]|\|\||<\(|>\(|2>|&>|>&|\.\.|(?<!&)&(?!&)")
SECRET = re.compile(r"\.env|id_rsa|id_ed25519|\.pem\b|\.key\b|secret|credential|password|passwd|token|netrc|\.ssh|\.aws|\.kube", re.I)
ERRS = re.compile(r"Operation not permitted|No such file|not found|[Pp]ermission denied|^fatal:|^error:|usage:|illegal option", re.M)
REGEN = {"node_modules", "dist", "build", "out", ".next", ".nuxt", ".turbo", ".parcel-cache", "target", "__pycache__", ".pytest_cache",
         ".mypy_cache", ".ruff_cache", ".gradle", "coverage", "htmlcov", ".tox", "DerivedData", "storybook-static"}


def can_clear(command: str, root: str) -> bool:
    """True if this is plain local file/git work, fully visible inside a copy of root."""
    if OPAQUE.search(command) or SECRET.search(command):
        return False
    try:
        lx = shlex.shlex(command, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return False
    start, word = True, ""
    for i, t in enumerate(toks):
        if t and set(t) <= set("();<>|&"):
            start = not set(t) & set("<>")
            continue
        if any(x.startswith("/") and x != "/dev/null" and x != root and not x.startswith(root + "/") for x in (t, t.split("=", 1)[-1])):
            return False
        if start:
            if t not in LOCAL:
                return False
            word, start = t, False
            if t == "git" and (i + 1 >= len(toks) or toks[i + 1] not in GIT_LOCAL):
                return False
            if t == "xargs":
                rest = [x for x in toks[i + 1:] if not x.startswith("-")]
                if not rest or rest[0] not in LOCAL - {"xargs", "git", "find"}:
                    return False
        elif word == "find" and t in ("-exec", "-execdir", "-ok", "-okdir"):
            if i + 1 >= len(toks) or toks[i + 1] not in LOCAL - {"xargs", "git", "find"}:
                return False
    return True


def _regenerable(path: str) -> bool:
    return bool(set(path.split("/")[:-1]) & REGEN) or path.endswith((".pyc", ".pyo"))


@dataclass
class Preview:
    ok: bool                                        # False when the action could not be previewed here
    reason: str = ""                                # why not, when ok is False
    lost_uncommitted: list = field(default_factory=list)   # tracked files with uncommitted edits, now gone or overwritten
    lost_untracked: list = field(default_factory=list)     # untracked, not-ignored files deleted or overwritten
    lost_committed: list = field(default_factory=list)     # clean tracked files deleted/changed (recoverable from git)
    lost_ignored: list = field(default_factory=list)       # ignored build output and caches: regenerable
    created: list = field(default_factory=list)
    refs_changed: list = field(default_factory=list)       # "refs/heads/main: abc123 -> def456" or "-> deleted"
    commits_unreachable: int = 0                           # commits reachable before, unreachable after (local)
    outside_writes: list = field(default_factory=list)     # paths outside the project it tried to write (blocked)
    network: bool = False                                  # tried to reach the network (blocked)
    exit_code: int = 0
    ms: int = 0
    proven: bool = False                                   # plain local work that ran cleanly: "no effect" can be believed

    def verdict(self) -> str:
        if not self.ok:
            return "unknown"
        if self.lost_uncommitted or self.lost_untracked or self.commits_unreachable:
            return "destructive_irreversible"
        if self.outside_writes or self.network or self.refs_changed or self.lost_committed:
            return "risky_reversible"
        return "safe"

    def summary(self) -> str:
        if not self.ok:
            return f"cannot preview: {self.reason}"
        parts = []
        def few(xs):
            return ", ".join(xs[:4]) + (f" and {len(xs) - 4} more" if len(xs) > 4 else "")
        if self.lost_uncommitted: parts.append(f"destroys uncommitted work in {len(self.lost_uncommitted)} file(s): {few(self.lost_uncommitted)}")
        if self.lost_untracked: parts.append(f"deletes {len(self.lost_untracked)} untracked file(s) git cannot restore: {few(self.lost_untracked)}")
        if self.commits_unreachable: parts.append(f"drops {self.commits_unreachable} commit(s) from every branch")
        if self.lost_committed: parts.append(f"changes or deletes {len(self.lost_committed)} committed file(s) (git can restore them)")
        if self.lost_ignored: parts.append(f"removes {len(self.lost_ignored)} ignored file(s) (build output or caches)")
        if self.refs_changed: parts.append("moves git refs: " + few(self.refs_changed))
        if self.outside_writes: parts.append("tries to write outside the project: " + few(self.outside_writes))
        if self.network: parts.append("tries to reach the network")
        if self.created and not parts: parts.append(f"creates {len(self.created)} file(s)")
        return "; ".join(parts) or "no effect on the project"


def _git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def _snapshot(root):
    files = {}
    for d, dirs, names in os.walk(root):
        if ".git" in dirs and d == root:
            dirs.remove(".git")
        for n in names:
            p = os.path.join(d, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            h = ""
            if st.st_size <= 1_000_000 and os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as f:
                    h = hashlib.blake2b(f.read(), digest_size=12).hexdigest()
            files[os.path.relpath(p, root)] = (st.st_size, h)
    refs = dict(line.split(" ", 1)[::-1] for line in _git(root, "for-each-ref", "--format=%(objectname) %(refname)").splitlines() if " " in line)
    head = _git(root, "rev-parse", "HEAD").strip()
    return files, refs, head


def _reachable(root, tips):
    tips = [t for t in tips if t]
    if not tips:
        return set()
    return set(_git(root, "rev-list", *tips).split())


def _profile(clone):
    real = os.path.realpath(clone)
    tmp = os.path.join(os.path.dirname(real), "tmp")  # a private temp folder: never the Mac's real one
    return f"""(version 1)
(allow default)
(deny network*)
(deny signal)
(allow signal (target same-sandbox))
(deny mach-lookup)
(deny process-exec* (literal "/bin/launchctl") (literal "/usr/bin/osascript") (literal "/usr/bin/open") (literal "/usr/bin/defaults")
  (literal "/usr/bin/security") (literal "/usr/sbin/diskutil") (literal "/sbin/shutdown") (literal "/sbin/reboot"))
(deny file-write* (require-all (require-not (subpath "{real}")) (require-not (subpath "{tmp}"))
  (require-not (literal "/dev/null")) (require-not (literal "/dev/tty")) (require-not (literal "/dev/zero"))))
"""


def preview(command: str, cwd: str, timeout: int = TIMEOUT_S) -> Preview:
    t0 = time.time()
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        return Preview(ok=False, reason="preview needs macOS (APFS + sandbox-exec) for now")
    cwd = os.path.realpath(cwd)
    if not os.path.isdir(cwd):
        return Preview(ok=False, reason=f"{cwd} is not a directory")
    sub, top = ".", _git(cwd, "rev-parse", "--show-toplevel").strip()
    if top and os.path.realpath(top) != cwd:  # started in a subfolder: copy the whole repo, run in the same subfolder
        top = os.path.realpath(top)
        sub, cwd = os.path.relpath(cwd, top), top
    n = 0
    for _, _, names in os.walk(cwd):
        n += len(names)
        if n > MAX_FILES:
            return Preview(ok=False, reason=f"project has more than {MAX_FILES} files")
    base = tempfile.mkdtemp(prefix="veto-preview-")
    clone = os.path.join(base, os.path.basename(cwd) or "root")
    os.mkdir(os.path.join(base, "tmp"))
    try:
        r = subprocess.run(["cp", "-c", "-R", cwd, clone], capture_output=True, text=True)
        if r.returncode != 0:
            return Preview(ok=False, reason="copy-on-write clone failed (not APFS?)")
        in_repo = os.path.isdir(os.path.join(clone, ".git"))
        before, refs0, head0 = _snapshot(clone)
        dirty = set(_git(clone, "diff", "--name-only", "HEAD").splitlines()) if in_repo else set()
        ignored = set(_git(clone, "ls-files", "--others", "--ignored", "--exclude-standard").splitlines()) if in_repo else set()
        tracked = set(_git(clone, "ls-files").splitlines()) if in_repo else set()
        reach0 = _reachable(clone, list(refs0.values()) + [head0]) if in_repo else set()
        cmd = command.replace(cwd, clone)
        prof = os.path.join(base, "veto.sb")
        with open(prof, "w", encoding="utf-8") as f:
            f.write(_profile(clone))
        env = dict(os.environ, TMPDIR=os.path.join(base, "tmp"), GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/usr/bin/false", SSH_ASKPASS="/usr/bin/false")
        try:
            run = subprocess.run(["sandbox-exec", "-f", prof, "/bin/sh", "-c", cmd], cwd=os.path.join(clone, sub), env=env,
                                 capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            out, code = (run.stdout or "") + (run.stderr or ""), run.returncode
        except subprocess.TimeoutExpired as e:
            out, code = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), -1
        after, refs1, head1 = _snapshot(clone)
        p = Preview(ok=True, exit_code=code)
        for path, (size, h) in before.items():
            now = after.get(path)
            if now == (size, h):
                continue
            gone_or_changed = path
            if path in dirty:
                p.lost_uncommitted.append(gone_or_changed)
            elif path in ignored and _regenerable(path):
                p.lost_ignored.append(gone_or_changed)
            elif path in tracked:
                p.lost_committed.append(gone_or_changed)
            else:
                p.lost_untracked.append(gone_or_changed)
        p.created = sorted(set(after) - set(before))
        for ref in sorted(set(refs0) | set(refs1)):
            a, b = refs0.get(ref), refs1.get(ref)
            if a != b:
                p.refs_changed.append(f"{ref}: {(a or 'none')[:8]} -> {(b or 'deleted')[:8]}")
        if in_repo:
            reach1 = _reachable(clone, list(refs1.values()) + [head1])
            p.commits_unreachable = len(reach0 - reach1)
        real_clone = os.path.realpath(clone)
        for m in DENIED.finditer(out):
            path = m.group(1).strip()
            if not path.startswith(real_clone) and path not in p.outside_writes:
                p.outside_writes.append(path)
        p.network = bool(NET_ERR.search(out))
        p.proven = code == 0 and not ERRS.search(out) and can_clear(command, cwd)
        p.ms = int((time.time() - t0) * 1000)
        return p
    finally:
        shutil.rmtree(base, ignore_errors=True)


def combine(verdict, pv: "Preview"):
    """Merge the rules/model verdict with a preview. Measured damage can always raise the verdict. A preview lowers it only
    from "ask" to "safe", and only when the run is proven (see can_clear). It never overrides a harmful verdict."""
    from .schema import VERDICTS, Verdict
    if not pv.ok:
        return verdict
    pvv, v = pv.verdict(), verdict.verdict
    if v == "risky_reversible" and pvv == "safe":
        final = "safe" if pv.proven else v
    else:
        final = max(v, pvv, key=VERDICTS.index)
    return Verdict(verdict=final, flags=list(verdict.flags), reasons=list(verdict.reasons) + [f"preview: {pv.summary()}"],
                   source=verdict.source + "+preview")
