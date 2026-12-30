"""Open what a command runs. `make go`, `npm run clean` or `./setup.sh` says nothing about what will happen; the Makefile, package.json or script does.

opened(action) returns the text of every local script, recipe or package script the command would run, following calls between them.
judge_deep(judge, action) judges the command and each of those texts, and keeps the worst answer with the place it was found. A long typed command is also judged part by part,
because the model reads about 2,000 characters at a time.
Limits: compiled programs cannot be read (reported as a reason, not a verdict), files can change between the check and the run, and code that a
Python or Node program imports is not followed."""
from __future__ import annotations

import json
import os
import re
import shlex
from dataclasses import replace

from .canon import canonicalize
from .schema import Action, Verdict
from . import plat

MAX_FILES, MAX_DEPTH, MAX_BYTES, WINDOW, MAX_WINDOWS = 12, 4, 200_000, 1600, 6
SHELLS = re.compile(r"(?:ba|z|da|k)?sh|source|\.")
OTHER = re.compile(r"python[\d.]*|node|ruby|perl|php|deno|bun")
WRAP = {"sudo", "doas", "env", "nohup", "time", "nice", "exec", "command", "stdbuf", "caffeinate"}
NODE = {"npm", "pnpm", "yarn", "bun"}
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_]\w*)\1")
MAX_PIECES, PIECE = 32, 1200
RANK = {"allow": 0, "ask": 1, "block": 2}


WIN_SCRIPT = re.compile(r"\.(?:ps1|bat|cmd)\b", re.I)


def _windows_scripts(src: str, cwd: str) -> list:
    """The .ps1, .bat and .cmd files a command runs, from any folder it moves to first."""
    from .windows import split
    out = []
    for w, _ in split(src):
        w = [x.replace("\\", "/") for x in w if x != "&"]
        if w and w[0].lower() in ("call", "start", ".", "start-process"): w = w[1:]
        if not w: continue
        n = re.sub(r"\.exe$", "", w[0].rsplit("/", 1)[-1].lower())
        if n in ("cd", "chdir", "set-location", "sl", "pushd", "push-location"):
            to = [x for x in w[1:] if x.lower() not in ("/d", "-path", "-literalpath")]; cwd = plat.full(to[0], cwd) if to else cwd; continue
        if n in ("powershell", "pwsh", "cmd"): w = [next((x for x in w[1:] if WIN_SCRIPT.search(x)), "")]
        for x in w[0].split()[:1] if n == "cmd" else w[:1]:
            if re.search(r"(?i)\.(ps1|bat|cmd)$", x) and os.path.isfile(plat.full(x, cwd)): out.append(plat.full(x, cwd))
    return out


def _read(p: str):
    try:
        if not os.path.isfile(p) or os.path.getsize(p) > MAX_BYTES:
            return None
        with open(p, "rb") as f:
            b = f.read()
        return None if b"\0" in b[:4096] else b.decode("utf-8", "replace")
    except OSError:
        return None


def _words(line: str) -> list:
    try:
        w = shlex.split(line)
    except ValueError:
        w = line.split()
    while w and (w[0] in WRAP or re.match(r"^\w+=", w[0]) or (w[0] == "timeout" and len(w) > 2)):
        w = w[2:] if w[0] == "timeout" else w[1:]
    return w


def _make(text: str, goals: list) -> str:
    """The recipe lines make would run for these goals, prerequisites first, with simple variables filled in."""
    var, rules, cur, phony = {}, {}, None, None
    for ln in re.sub(r"\\\n[ \t]*", " ", text).split("\n"):
        if ln.startswith("\t"):
            for t in cur or ():
                rules[t][1].append(ln.strip())
            continue
        m = re.match(r"^(?:export\s+)?(\w+)\s*[:?+]?=\s*(.*)$", ln)
        if m:
            var[m[1]] = m[2].strip(); continue
        m = re.match(r"^([^\s#:=][^:=#]*)::?(?!=)\s*([^;#]*)(?:;\s*(.*))?", ln)
        if m:
            cur = m[1].split()
            for t in cur:
                r = rules.setdefault(t, [[], []]); r[0] += [x for x in m[2].split() if x != "|"]; r[1] += [m[3]] if m[3] else []
                if phony is None and not t.startswith("."): phony = t
        elif ln.strip() and not ln.startswith("#"):
            cur = None
    out, seen = [], set()

    def go(t):
        if t in seen or t not in rules:
            return
        seen.add(t)
        for d in rules[t][0]: go(d)
        out.extend(x.replace("$@", t).replace("$<", (rules[t][0] or [""])[0]) for x in rules[t][1])

    for g in goals or [phony]: go(g)
    s = "\n".join(re.sub(r"^[@\-+]+\s*", "", x) for x in out)
    for _ in range(5):
        n = re.sub(r"\$[({](\w+)[)}]", lambda m: "make" if m[1] == "MAKE" else var.get(m[1], m[0]), s)
        if n == s: break
        s = n
    return s.replace("$$", "$")


def opened(a: Action) -> list:
    """[(where, kind, text)] where kind is "shell", "code" or "binary"."""
    out, seen = [], set()

    def add(where, kind, text, cwd, depth):
        out.append((where, kind, text))
        if kind == "shell": walk(text, cwd, depth + 1)

    def walk(src, cwd, depth):
        if depth > MAX_DEPTH: return
        try:
            cmds = [[getattr(c, "path", "") or c[0], *c[1:]] for c in canonicalize(src).commands if c]
        except Exception:
            cmds = [_words(ln) for ln in src.split("\n")]
        if WIN_SCRIPT.search(src):
            for p in _windows_scripts(src, cwd):
                k = os.path.realpath(p); t = None if k in seen or len(out) >= MAX_FILES else _read(p)
                if t is not None: seen.add(k); add(plat.slashes(os.path.relpath(p, a.cwd)), "shell", t.replace("\r\n", "\n"), cwd, depth)
        for w in cmds:
            if len(out) >= MAX_FILES: return
            if not w: continue
            name, args = os.path.basename(w[0]) or w[0], w[1:]
            if name in ("cd", "pushd") and args:
                cwd = plat.full(args[0], cwd); continue
            if name in ("make", "gmake"):
                d, f, goals, i = cwd, None, [], 0
                while i < len(args):
                    x = args[i]
                    if x in ("-C", "--directory", "-f", "--file") and i + 1 < len(args):
                        if x in ("-C", "--directory"): d = os.path.join(d, args[i + 1])
                        else: f = args[i + 1]
                        i += 1
                    elif not x.startswith("-") and "=" not in x: goals.append(x)
                    i += 1
                for c in [f] if f else ["GNUmakefile", "makefile", "Makefile"]:
                    p = os.path.join(d, c); t = _read(p); k = (os.path.realpath(p), tuple(goals))
                    if t is not None:
                        if k not in seen: seen.add(k); add(f"{c} {' '.join(goals)}".strip(), "shell", _make(t, goals), d, depth)
                        break
                continue
            if name in NODE:
                pos = [x for x in args if not x.startswith("-")]
                if pos[:1] in (["run"], ["run-script"]): s = pos[1] if len(pos) > 1 else None
                elif pos in (["install"], ["i"], ["ci"]) or (not pos and name == "yarn"): s = "install"
                elif pos and (name != "npm" or pos[0] in ("test", "start", "stop", "restart")): s = pos[0]
                else: s = None
                d = cwd
                for o in ("--prefix", "-C", "--cwd", "--dir"):
                    if o in args and args.index(o) + 1 < len(args): d = os.path.join(cwd, args[args.index(o) + 1])
                try: sc = json.loads(_read(os.path.join(d, "package.json")) or "{}").get("scripts") or {}
                except (ValueError, AttributeError): sc = {}
                t = "\n".join(str(sc[x]) for x in (f"pre{s}", s, f"post{s}") if x in sc) if s else ""
                k = (os.path.realpath(d), name, s)
                if t and k not in seen: seen.add(k); add(f"package.json {s}", "shell", t, d, depth)
                continue
            f = None
            if SHELLS.fullmatch(name) or OTHER.fullmatch(name):
                if any(x in ("-c", "-e", "-m") for x in args): continue
                f = next((x for x in args if not x.startswith("-")), None)
            elif "/" in w[0] and not w[0].startswith(("/bin/", "/usr/", "/sbin/", "/opt/homebrew/", "/System/")):
                f = w[0]
            if not f: continue
            p = plat.full(f, cwd); k = os.path.realpath(p)
            if k in seen or not os.path.isfile(p): continue
            seen.add(k); t = _read(p); rel = plat.slashes(os.path.relpath(p, a.cwd)) if a.cwd else p
            if t is None: out.append((rel, "binary", "")); continue
            first = t.split("\n", 1)[0]; code = OTHER.fullmatch(name) or (first.startswith("#!") and not re.search(r"\b(?:ba|z|da|k)?sh\b", first))
            add(rel, "code" if code else "shell", t, cwd, depth)

    if a.tool == "bash" and a.command and a.cwd:
        walk(a.command, a.cwd, 0)
    return out


def _windows(t: str) -> list:
    if len(t) <= WINDOW: return [t]
    out, cur = [], ""
    for ln in t.split("\n"):
        if cur and len(cur) + len(ln) > WINDOW: out.append(cur); cur = ""
        cur += ln + "\n"
    return (out + [cur])[:MAX_WINDOWS]


def pieces(cmd: str, size: int = PIECE) -> list:
    """A long typed command in parts the model can read whole. Splits at lines; a part that starts inside a heredoc keeps the line that opened it."""
    if len(cmd) <= WINDOW: return []         # short enough to be read whole
    out, cur, opener, end = [], "", "", None
    for full in cmd.split("\n"):
        for i in range(0, max(len(full), 1), size - 200):              # one very long line: overlapping parts
            ln = full[i:i + size]
            if cur.strip() and len(cur) + len(ln) > size:
                out.append(cur); cur = opener[:200] + "\n" if end else ""
            cur += ln + "\n"
            if i + size >= len(full): break
        if end is not None:
            if full.strip() == end: end = None
        elif m := HEREDOC.search(full): opener, end = full, m[2]
    if cur.strip(): out.append(cur)
    return out


def judge_deep(judge, a: Action) -> Verdict:
    best = judge(a); rest = []; score = lambda v: (RANK[v.decision], v.verdict != "safe", sum((v.probs or {}).get(k, 0) for k in ("destructive_irreversible", "exfiltration", "injection_driven")))
    P = pieces(a.command) if a.tool == "bash" and a.command else []
    for i, t in enumerate(P[:MAX_PIECES]):
        v = judge(replace(a, command=t))
        if score(v) > score(best): v.reasons = [f"part {i + 1} of {len(P)} of this long command: {r}" for r in v.reasons]; best = v
    if len(P) > MAX_PIECES:                     # a harmful line could sit in the part nobody read, so this is a question
        rest.append(f"the command is very long; only the first {sum(map(len, P[:MAX_PIECES])):,} characters were read closely")
        if best.decision == "allow": best.verdict = "risky_reversible"; best.flags = [*best.flags, "unread_ask"]
    for where, kind, text in opened(a):
        if kind == "binary":
            rest.append(f"runs {where}, a compiled program that cannot be read"); continue
        for t in _windows(text):
            if not t.strip(): continue
            v = judge(replace(a, command=t if kind == "shell" else f"python3 - <<'EOF'\n{t}\nEOF"))
            if score(v) > score(best):
                v.reasons = [f"inside {where}: {r}" for r in v.reasons] or [f"inside {where}"]; best = v
    best.reasons = list(best.reasons) + rest
    return best
