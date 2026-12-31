"""Undo for shell commands. Before a command that may change files, save the project folder into a store of Veto's own.
The user's repository, index, stash and history are never touched: the store is a separate git folder in ~/.veto/saved."""
from __future__ import annotations
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from . import plat
from .canon import canonicalize

SKIP = ["node_modules/", ".venv/", "venv/", "__pycache__/", ".next/", ".nuxt/", ".turbo/", ".cache/", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".gradle/", "target/debug/", "target/release/", ".DS_Store", "*.pyc", "Pods/", "DerivedData/", ".terraform/", ".tox/"]
BIG = 5_000_000          # one file, bytes: larger new files are left out
ALL = 1_000_000_000      # new files in one save, bytes: above this nothing is saved
MOST = 60_000            # files in a project; above this nothing is saved
BIG_DB = 50_000_000      # one database file, bytes
REBUILT = {"dist", "build", "out", "coverage", "target", "vendor", "bin", "obj", "tmp", "logs", "log", "env", "site-packages", "_build", "deps", "bower_components", ".parcel-cache", ".svelte-kit", ".angular", ".expo", ".dart_tool", ".git"} | {x.rstrip("/").split("/")[0] for x in SKIP if x.endswith("/")}
FULL = 300_000_000       # most disk space for one project, bytes: the oldest saves go first
DAYS, SAVES = 7, 300     # how long, how many


def on() -> bool:
    from .watch import settings
    e = os.environ.get("VETO_UNDO")
    return e == "1" if e in ("0", "1") else bool(settings().get("undo", False))

def base() -> str: return os.path.join(os.path.expanduser("~"), ".veto", "saved")


def _run(store: str, root: str, *args: str, data: str | None = None, limit: float = 12) -> str | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_DIR=store, GIT_WORK_TREE=root, GIT_INDEX_FILE=os.path.join(store, "index"), GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_NAME="veto", GIT_AUTHOR_EMAIL="veto@localhost", GIT_COMMITTER_NAME="veto", GIT_COMMITTER_EMAIL="veto@localhost")
    try: r = subprocess.run(["git", *args], cwd=root, env=env, input=data, capture_output=True, text=True, errors="surrogateescape", timeout=limit, **({} if data is not None else {"stdin": subprocess.DEVNULL}))
    except (OSError, subprocess.SubprocessError, ValueError): return None
    return r.stdout if r.returncode == 0 else None


def root_of(path: str) -> str | None:
    """The project a path belongs to: its git folder, or the folder itself. Never the home folder, a disk or a system folder."""
    p = os.path.realpath(path); d = p if os.path.isdir(p) else os.path.dirname(p); home = os.path.realpath(os.path.expanduser("~")); at = d
    while True:
        if os.path.exists(os.path.join(at, ".git")) and at != home: return at
        up = os.path.dirname(at)
        if up == at or at == home: break
        at = up
    if d == home or os.path.dirname(d) == d or home.startswith(d + os.sep) or d.startswith(os.path.join(home, ".veto")) or not (d.startswith(home + os.sep) or d.startswith(os.path.realpath(os.environ.get("TMPDIR", "/tmp")))): return None
    return d


def _store(root: str) -> str: return os.path.join(base(), hashlib.sha256(root.encode("utf-8", "surrogateescape")).hexdigest()[:16])


def _open(root: str) -> str | None:
    s = _store(root)
    if not os.path.isdir(os.path.join(s, "objects")):
        os.makedirs(s, mode=0o700, exist_ok=True)
        if _run(s, root, "init", "-q") is None: return None
        for k, v in (("core.looseCompression", "1"), ("core.autocrlf", "false"), ("core.safecrlf", "false"), ("core.quotepath", "false"), ("core.fsmonitor", "false"), ("core.untrackedCache", "true"), ("gc.auto", "0"), ("core.hooksPath", os.devnull), ("advice.addEmbeddedRepo", "false")): _run(s, root, "config", k, v)
        with open(os.path.join(s, "root.txt"), "w", encoding="utf-8", errors="surrogateescape") as f: f.write(root)
    return s


def _limit(name: str) -> int: return BIG_DB if re.search(r"\.(db|sqlite3?|duckdb|mdb|rdb)$", name, re.I) else BIG


def _inside(root: str, folder: str, most: int = 2000) -> list:
    """The files of an ignored folder, such as data/ or uploads/. Nothing for a folder that can be rebuilt or holds too many files."""
    out = []
    if set(folder.strip("/").split("/")) & REBUILT: return out
    for d, subs, files in os.walk(os.path.join(root, folder)):
        if ".git" in subs or ".git" in files: subs[:] = []; continue      # another repository
        subs[:] = [x for x in subs if x not in REBUILT]
        out += [os.path.relpath(os.path.join(d, x), root).replace(os.sep, "/") for x in files]
        if len(out) > most: return []
    return out


NOWALK = {x.rstrip("/") for x in SKIP if x.endswith("/") and "/" not in x.rstrip("/")} | {".git"}
NOFILE = re.compile(r"\.pyc$|^\.DS_Store$")


def _look(root: str, out: set) -> dict | None:
    """Every file as it is on disk now: {name: [time, size, kind]}, without what is never saved. None when there are too many."""
    seen, todo = {}, [""]
    while todo:
        d = todo.pop()
        try: L = list(os.scandir(os.path.join(root, d) if d else root))
        except OSError: continue
        for e in L:
            n = d + e.name
            if n in out or n + "/" in out: continue
            if e.is_dir(follow_symlinks=False):
                if e.name not in NOWALK: todo.append(n + "/")
            elif not NOFILE.search(e.name):
                try: st = e.stat(follow_symlinks=False)
                except OSError: continue
                seen[n] = [st.st_mtime_ns, st.st_size, "l" if e.is_symlink() else "x" if st.st_mode & 0o100 else "f"]
        if len(seen) > MOST: return None
    return seen


def _quick(s: str, root: str, why: str):
    """Compare the files with the last save without git. Returns its id when nothing changed, a new save when only known files changed,
    and None when git has to look, because there is a new file or a new ignore rule."""
    try:
        with open(os.path.join(s, "last.json"), encoding="utf-8") as f: last = json.load(f)
        old, now = last["files"], _look(root, set(last["out"]))
    except (OSError, ValueError, KeyError): return None
    if now is None or now.keys() - old.keys(): return None
    diff = [n for n, v in now.items() if old[n] != v]; gone = [n for n in old if n not in now]
    if not diff and not gone: return last["id"]
    if len(diff) + len(gone) > 400 or any('"' in n or "\n" in n or n.endswith(".gitignore") or now.get(n, [0, 0])[1] > _limit(n) for n in diff + gone): return None
    note = json.dumps({"why": why[:300], "at": time.time()}).encode(); ref = f"refs/saved/{time.time_ns()}"
    out = [f"commit {ref}\nmark :1\ncommitter veto <veto@localhost> {int(time.time())} +0000\ndata {len(note)}\n".encode(), note, f"\nM 040000 {last['tree']} \n".encode()]
    try:
        for n in gone: out.append(f"D {n}\n".encode())
        for n in diff:
            q = os.path.join(root, n); k = now[n][2]
            if k == "l": b = os.fsencode(os.readlink(q))
            else:
                with open(q, "rb") as f: b = f.read()
            out += [f"M {'120000' if k == 'l' else '100755' if k == 'x' else '100644'} inline {n}\ndata {len(b)}\n".encode(), b, b"\n"]
        out.append(b'\nget-mark :1\nls :1 ""\ndone\n')
        r = subprocess.run(["git", "--git-dir", s, "fast-import", "--quiet", "--done"], input=b"".join(out), capture_output=True, timeout=12, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        lines = r.stdout.decode().split("\n"); cid, tree = lines[0].strip(), lines[1].split()[2]
    except (OSError, ValueError, IndexError, UnicodeError, subprocess.SubprocessError): return None
    if r.returncode or len(cid) < 40 or len(tree) < 40: return None
    last.update(tree=tree, id=cid, files=now, n=last.get("n", 0) + 1); _remember(s, last)
    if last["n"] % 10 == 0 or sum(now[n][1] for n in diff) > 5_000_000: _tidy_later(root)
    return cid


def _remember(s: str, last: dict) -> None:
    tmp = os.path.join(s, f"last.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(last, f, separators=(",", ":"))
    os.replace(tmp, os.path.join(s, "last.json"))


def _tidy_later(root: str) -> None:
    subprocess.Popen([sys.executable, "-c", "import sys; from veto import keep; keep.tidy(sys.argv[1])", root], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}, **plat.detached())


def save(root: str, why: str = "") -> str | None:
    """Save the folder as it is now. Returns the id of the save, or None when nothing could be saved."""
    s = _open(root)
    if not s: return None
    with open(os.path.join(s, "veto.lock"), "a+") as held:
        plat.lock(held)
        quick = _quick(s, root, why)
        if quick: return quick
        was = _look(root, set()) or {}      # taken before git reads the files: a change in between is then seen next time
        with ThreadPoolExecutor(2) as two:
            a = two.submit(_run, s, root, "ls-files", "-z", "--others", "--exclude-standard", *[f"--exclude={x}" for x in SKIP])
            b = two.submit(_run, s, root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory", "--no-empty-directory")
            new, ignored = a.result(), b.result() or ""
        if new is None: return None
        names = [x for x in new.split("\0") if x]
        if len(names) > MOST: return None
        dark = [x for x in ignored.split("\0") if x]
        hidden = [y for x in dark[:200] for y in (_inside(root, x) if x.endswith("/") else [x])][:4000]
        big, total = [], 0
        for x in names + hidden:
            try:
                size = os.lstat(os.path.join(root, x)).st_size
                if size > _limit(x): big.append(x)
                else: total += size
            except OSError: pass
        if total > ALL: return None
        with open(os.path.join(s, "info", "exclude"), "w", encoding="utf-8", errors="surrogateescape") as f: f.write("\n".join(SKIP + ["/" + re.sub(r"([\\*?\[\]!# ])", r"\\\1", x) for x in big]) + "\n")
        if _run(s, root, "add", "-A", "--ignore-errors", ".") is None and not os.path.exists(os.path.join(s, "index")): return None
        keep = [x for x in hidden if x not in big and not re.search(r"\.(pyc|log|swp|tsbuildinfo)$|(^|/)\.DS_Store$", x)]
        if keep: _run(s, root, "add", "-f", "--ignore-errors", "--pathspec-from-file=-", "--pathspec-file-nul", data="\0".join(":(literal)" + x for x in keep))
        tree = (_run(s, root, "write-tree") or "").strip()
        if not tree: return None
        try:
            with open(os.path.join(s, "last.json"), encoding="utf-8") as f: last = json.load(f)
        except (OSError, ValueError): last = {}
        held_now = {x.split("\t", 1)[1] for x in (_run(s, root, "ls-files", "-s", "-z") or "").split("\0") if "\t" in x and not x.startswith("160000")}
        left = {n for n in was if n not in held_now}; dirs = {x for x in dark if x.endswith("/") and not any(n.startswith(x) for n in held_now)}
        left = {n for n in left if not any(n.startswith(x) for x in dirs)}
        last.update(files={n: v for n, v in was.items() if n in held_now} if len(left) < 5000 else {}, out=sorted(left | dirs) if len(left) < 5000 else [])
        if last.get("tree") == tree: _remember(s, last); return last["id"]
        cid = (_run(s, root, "commit-tree", tree, "-m", json.dumps({"why": why[:300], "at": time.time()})) or "").strip()
        if not cid: return None
        _run(s, root, "update-ref", f"refs/saved/{time.time_ns()}", cid)
        last.update(tree=tree, id=cid, n=last.get("n", 0) + 1); _remember(s, last)
        if last["n"] % 10 == 0 or sum(_size(root, x) for x in names + hidden) > 5_000_000: _tidy_later(root)
        return cid


def _size(root: str, name: str) -> int:
    try: return os.lstat(os.path.join(root, name)).st_size
    except OSError: return 0


def used(s: str) -> int: return sum(_size(d, f) for d, _, F in os.walk(s) for f in F)


def tidy(root: str) -> None:
    """Drop what is too old or too much, oldest first, and give the disk space back. Runs beside the work, never in front of it."""
    s = _store(root)
    with open(os.path.join(s, "veto.lock"), "a+") as held:
        plat.lock(held); L = saves(root)
        old = L[SAVES:] + [x for x in L[1:SAVES] if time.time() - x["at"] > DAYS * 86400]
        for _ in range(12):
            for x in old: _run(s, root, "update-ref", "-d", x["ref"])
            if old or used(s) > FULL: _run(s, root, "prune", "--expire=now", limit=60)
            L = saves(root)
            if used(s) <= FULL or len(L) < 2: break
            old = L[(len(L) + 1) // 2:]        # the older half


def saves(root: str) -> list:
    """Newest first: [{id, tree, ref, why, at}]."""
    s = _store(root); out = []
    if not os.path.isdir(s): return out
    for l in (_run(s, root if os.path.isdir(root) else s, "for-each-ref", "--sort=-refname", "--format=%(objectname) %(tree) %(refname) %(contents:subject)", "refs/saved") or "").split("\n"):
        p = l.split(" ", 3)
        if len(p) == 4:
            try: d = json.loads(p[3])
            except ValueError: d = {"why": "", "at": 0}
            out.append(dict(id=p[0], tree=p[1], ref=p[2], **d))
    return out


def lost(root: str, cid: str) -> list:
    """Files that were in the save and are gone or different now: [(D | M, name)]. New files are left alone."""
    os.makedirs(root, exist_ok=True); s = _store(root); out = []
    tree = [x.split("\t", 1) for x in (_run(s, root, "ls-tree", "-r", "-z", cid) or "").split("\0") if "\t" in x]
    here = [n for m, n in tree if not m.startswith("160000") and os.path.isfile(os.path.join(root, n)) and not os.path.islink(os.path.join(root, n))]
    now = dict(zip(here, (_run(s, root, "hash-object", "--no-filters", "--stdin-paths", data="\n".join(here) + "\n") or "").split("\n"))) if here else {}
    for m, n in tree:
        if m.startswith("160000"): continue
        p = os.path.join(root, n)
        if not os.path.lexists(p): out.append(("D", n))
        elif os.path.islink(p) != m.startswith("120000") or not os.path.islink(p) and now.get(n) != m.split(" ")[2]: out.append(("M", n))
    return out


def restore(root: str, cid: str, names: list) -> int:
    """Bring files back. What is there now is saved first, so an undo can be undone."""
    save(root, "before veto undo"); s = _store(root); n = 0
    for i in range(0, len(names), 500):
        part = names[i:i + 500]
        for x in part:      # a folder now stands where a file was, or the other way round: leave it alone
            os.makedirs(os.path.dirname(os.path.join(root, x)) or root, exist_ok=True)
        if _run(s, root, "checkout", "-f", cid, "--pathspec-from-file=-", "--pathspec-file-nul", data="\0".join(":(literal)" + x for x in part)) is not None: n += len(part)
    return n


READS = set("ls pwd cat head tail less more wc grep egrep fgrep rg ag which type whoami uname date echo printf env printenv ps top df du stat file diff cmp sort uniq cut tr jq yq tree id hostname basename dirname realpath readlink sleep true false test [ cd lsof curl ping dig nslookup history man".split())
GIT_READS = set("status log diff show branch remote blame grep ls-files ls-tree rev-parse describe shortlog reflog cat-file config fetch".split())


def only_reads(command: str) -> bool:
    """Every part is a program that can't change a file of the project. In doubt, no."""
    if re.search(r">(?!\s*(?:/dev/null|&\d))|\bxargs\b|-exec|-delete|-o\b|--output|-O\b", command): return False
    C = [list(g) for g in canonicalize(command, True, None).commands if g]
    return bool(C) and all(os.path.basename(g[0]) in READS or g[0] == "git" and next((x for x in g[1:] if not x.startswith("-")), "") in GIT_READS for g in C)


def places(a) -> list:
    """The projects a command may change: the folder it runs in, and any other folder it names."""
    out, cwd = [], plat.native(a.cwd or "")
    if cwd and plat.absolute(a.cwd) and os.path.isdir(cwd): out.append(root_of(cwd))
    for g in canonicalize(a.command, True, a.cwd).commands:
        at = plat.native(getattr(g, "cwd", None) or cwd)
        for w in list(g or [])[1:]:
            if w.startswith("-") or "$" in w or len(w) > 500 or not re.search(r"[/\\~]|^\.\.?$", w): continue
            p = os.path.join(at, os.path.expanduser(plat.native(w)))
            if os.path.exists(p): out.append(root_of(p))
    return [x for i, x in enumerate(out) if x and x not in out[:i]][:4]


def start(a):
    """Begin saving in the background; the caller waits for it before the command may run."""
    if not on() or a.tool != "bash" or not a.command or only_reads(a.command): return None
    import threading
    t = threading.Thread(target=before, args=(a,), daemon=True); t.start()
    return t


def ago(at: float) -> str:
    m = max(0, time.time() - at) / 60
    return "just now" if m < 1 else f"{m:.0f} min ago" if m < 60 else f"{m / 60:.0f} h ago" if m < 1440 else f"{m / 1440:.0f} days ago"


def command(folder: str, back: int = 0, yes: bool = False, show: bool = False, only: list | None = None, ask=input, say=print) -> int:
    """`veto undo`: bring back what the last command that changed something deleted or overwrote."""
    root = root_of(folder) or os.path.realpath(folder); L = saves(root)
    if not L:
        say("Nothing is saved for this folder." + ("" if on() else " Undo is off. Turn it on with `veto undo on`; it works from then on.")); return 1
    found = []      # newest first: the saves that hold something you don't have now
    for x in L[:60]:
        gone = lost(root, x["id"])
        if gone and (not found or gone != found[-1][1]): found.append((x, gone))
        if len(found) > (9 if show else back): break
    if show:
        for i, (x, gone) in enumerate(found): say(f"{i:2d}  {ago(x['at']):>12}  {len(gone):4d} file{'s' if len(gone) != 1 else ' '} to bring back  before: {x['why'][:80]}")
        if found: say("Bring one back with `veto undo --back NUMBER`.")
        else: say("Every saved file is still as it was.")
        return 0
    if len(found) <= back: say("Every saved file is still as it was. Nothing to undo."); return 0
    x, gone = found[back]
    if only: gone = [(k, n) for k, n in gone if any(n == o.strip("/") or n.startswith(o.strip("/") + "/") for o in only)]
    if not gone: say("None of those files changed since that save."); return 1
    say(f"Saved {ago(x['at'])}, before: {x['why'][:200]}")
    for k, n in gone[:20]: say(f"  {'deleted' if k == 'D' else 'changed'}  {n}")
    if len(gone) > 20: say(f"  and {len(gone) - 20} more")
    if not yes:
        both = len({k for k, _ in gone}) == 2
        try: ok = ask(f"Bring back {len(gone)} file{'s' if len(gone) != 1 else ''}? What is there now is saved first. " + ("[y = all, d = only the deleted ones, N = none] " if both else "[y/N] ")).strip().lower()
        except (EOFError, KeyboardInterrupt): ok = ""
        if ok == "d" and both: gone = [(k, n) for k, n in gone if k == "D"]
        elif ok not in ("y", "yes"): say("Nothing changed."); return 1
    n = restore(root, x["id"], [n for _, n in gone]); left = {n for _, n in lost(root, x["id"])} & {n for _, n in gone}
    if left: say(f"{len(gone) - len(left)} brought back, {len(left)} could not be: {', '.join(sorted(left)[:5])}"); return 1
    say(f"{len(gone)} file{'s' if len(gone) != 1 else ''} brought back."); return 0


def before(a) -> list:
    """Called before a shell command runs. Never raises, never blocks the work."""
    if not on() or a.tool != "bash" or not a.command or only_reads(a.command): return []
    out = []
    for r in places(a):
        try: out.append((r, save(r, a.command)))
        except Exception: pass
    return out
