"""Windows deletes (PowerShell and cmd), read as the `rm` the delete rule already understands. Nothing is run; this only reads text."""
from __future__ import annotations
import re

HINT = re.compile(r"(?i)(?<![\w-])(remove-item|clear-recyclebin|clear-content|format-volume|ri|rd|rmdir|del|erase|rm)(?![\w-])")
QUOTED = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_]\w*)\1.*?^\s*\2\s*$|@'\r?\n.*?^'@|@\"\r?\n.*?^\"@", re.S | re.M)      # text written to a file, not run
BUILD = ("bin", "obj", "debug", "release", "x64", "library", "temp", "testresults", "packages", ".vs", "tmp[-_.]*", "temp[-_.]*", "*.pdb", "*.obj", "*.cache", "*.bak", "*[-_.]tmp", "*[-_.]cache", "publish", "artifacts", "htmlcov", ".angular", ".svelte-kit", "logs", "cmakefiles", "deriveddatacache", "intermediate", ".nyc_output", "*.partial", "*.part", "*.crdownload", "crash-reports", "crashdumps", "*.dmp", "*.log", "thumbcache", ".ipynb_checkpoints", "storybook-static", ".output", ".vite", "bld", "ipch", "*.tlog", "*.suo", "*.user~", "*.tmp")      # what Windows projects build or can make again
LISTS = {"get-childitem", "gci", "dir", "ls", "get-item", "gi"}
TAKES = {"-path", "-literalpath", "-lp", "-filter", "-include", "-exclude", "-erroraction", "-ea", "-stream", "-credential", "-depth", "-warningaction", "-confirm:", "-name"}
HOMES = r"\$env:userprofile|\$home|%userprofile%|\$env:homepath|\$\{env:userprofile\}|%homedrive%%homepath%"
TEMPS = r"\$env:te?mp|%te?mp%|\$\{env:te?mp\}|\[(?:system\.)?io\.path\]::gettemppath\(\)|(?:[a-z]:)?/(?:users/[^/]+/appdata/local|windows)/temp"


def path(p: str) -> str:
    """C:\\Users\\me\\app -> /c/Users/me/app, so one set of path rules covers every system."""
    p = re.sub(r"^\\\\\?\\", "", p.strip().strip("'\"")).replace("\\", "/")
    p = re.sub(rf"(?i)^(?:{TEMPS})(?=/|$)", "/tmp", p); p = re.sub(rf"(?i)^(?:{HOMES})(?=/|$)", "~", p)
    p = re.sub(r"^/mnt/([a-zA-Z])(?=/|$)", r"\1:", p); p = re.sub(r"^/([a-zA-Z])(?=/)", r"\1:", p)
    m = re.match(r"^([a-zA-Z]):(.*)$", p)
    if not m: return p
    rest = "/" + m[2].strip("/") if m[2].startswith("/") else "/" + m[2]
    if rest in ("/", "/*", "/*.*"): return "/"
    if re.fullmatch(r"(?i)/(users|windows|program files( \(x86\))?|programdata)(/\*(\.\*)?)?", rest) or re.match(r"(?i)/windows/", rest): return "/System"
    if re.fullmatch(r"(?i)/users/[^/]+(/\*(\.\*)?)?", rest): return "~"
    return f"/{m[1].lower()}{rest}"


def split(text: str, strict: bool = False) -> list:
    """Statements as (words, joined to the one before by a pipe). A backslash is part of a path here, except in \\" inside a quoted string."""
    out, words, cur, q, i, piped, seen, inner = [], [], "", "", 0, False, False, False      # inner: between two \\" inside a quoted string
    def word():
        nonlocal cur, seen
        if cur or seen: words.append(cur)
        cur, seen = "", False
    def stop(p):
        nonlocal words, piped
        word()
        if words: out.append((words, piped))
        words, piped = [], p
    while i < len(text):
        c, nxt = text[i], text[i + 1:i + 2]
        if q:
            if c == "\\" and q == '"' and nxt == '"' and (inner or i + 2 < len(text) and text[i + 2] not in " \t\r\n;|&)"): cur += '"'; inner = not inner; i += 2; continue
            if c == q: q = ""
            else: cur += c
        elif c == "\\" and nxt == '"': cur += '"'; i += 2; continue
        elif c in "'\"": q, seen = c, True
        elif c == "`" and nxt in ("\n", "\r"): i += 2; continue
        elif c == "#" and not cur and not words:
            while i < len(text) and text[i] != "\n": i += 1
            continue
        elif c == "|": stop(nxt != "|"); i += nxt == "|"
        elif c in ";\n&{}": stop(False)
        elif c in " \t\r(),": word()
        elif c == ")": word()
        else: cur += c
        i += 1
    if strict and (q or inner): raise ValueError("a quote is never closed")
    stop(False); return out


def _options(words: list) -> tuple:
    """(paths, switches, values of named options) in PowerShell's way."""
    paths, on, val, i = [], set(), {}, 0
    while i < len(words):
        w = words[i]; k = w.lower()
        if re.match(r"-[a-z]", k):
            if k in TAKES and i + 1 < len(words):
                i += 1; val.setdefault(k, []).append(words[i])
                while k in ("-path", "-literalpath", "-lp", "-include") and i + 1 < len(words) and not words[i + 1].startswith("-"): i += 1; val[k].append(words[i])
            else: on.add(k)
        elif not re.match(r"\d?>", w): paths.append(w)
        i += 1
    for k in ("-path", "-literalpath", "-lp"): paths += val.get(k, [])
    return paths, on, val


def deletes(text: str, cwd: str | None = None, depth: int = 0) -> list:
    """[(target as written, path the rules read, whole folders?, folder it runs in, only a name pattern?)]"""
    if depth > 3 or not HINT.search(text): return []
    out, vars_, S, here, made = [], {}, split(QUOTED.sub("", text)), path(cwd) if cwd else None, set()
    def fill(w):
        for k, v in vars_.items(): w = re.sub(rf"(?i)\$\{{?{re.escape(k)}\}}?(?!\w)", lambda _: v, w)
        return w
    for n, (words, piped) in enumerate(S):
        if len(words) > 2 and words[0].startswith("$") and words[1] == "=":
            if len(words) == 3: vars_[words[0][1:]] = fill(words[2])
            elif words[2].lower() == "join-path" and len(words) == 5: vars_[words[0][1:]] = fill(words[3]).rstrip("/\\") + "/" + fill(words[4])
            continue
        words = [fill(w) for w in words]; name = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1].lower()); g = words[1:]
        if name in ("cd", "chdir", "set-location", "pushd", "sl") and g:
            to = path(next((x for x in g if not re.match(r"(?i)/d$|-", x)), ".")); here = to if to.startswith(("/", "~")) else f"{here}/{to}" if here else None; continue
        if name in ("bash", "sh", "zsh", "wsl") and g:
            k = next((i for i, x in enumerate(g) if re.fullmatch(r"-\w*c", x)), None)
            if k is not None and k + 1 < len(g): out += deletes(g[k + 1], here or cwd, depth + 1)
            continue
        if name in ("new-item", "ni", "mkdir", "md", "expand-archive", "compress-archive", "tar", "git"):      # what this command makes, it may remove
            if name != "git" or g[:1] in (["clone"], ["worktree"]):
                q, _, val = _options(g); made |= {path(x).rstrip("/") for x in q + val.get("-name", []) if re.search(r"\w", x)} - ({path(q[0])} if name in ("expand-archive", "compress-archive") and q else set())
                m = next((g[i + 1] for i, x in enumerate(g[:-1]) if x.lower() in ("-destinationpath", "-des", "-dest", "-c")), None)
                if m: made.add(path(m).rstrip("/"))
            continue
        if name in ("copy-item", "copy", "cpi", "robocopy", "xcopy"):
            q, _, val = _options(g); to = (val.get("-destination") or [""])[0] or next((g[i + 1] for i, x in enumerate(g[:-1]) if x.lower() == "-destination"), "") or (q[1] if len(q) > 1 else "")
            if to and path(to) not in (".", "..", "/", "~"): made.add(path(to).rstrip("/"))
            continue
        if name == "for" and "do" in [x.lower() for x in g]:
            k = [x.lower() for x in g].index("do"); var = next((x for x in g if re.fullmatch(r"%{1,2}\w", x)), None); src = next((g[i + 1] for i, x in enumerate(g[:k]) if x.lower() == "in" and i + 1 < k), None)
            if var and src: out += deletes(" ".join(f'"{x}"' if " " in x else x for x in (y.replace(var, src) for y in g[k + 1:])), here or cwd, depth + 1)
            continue
        if name == "forfiles":
            k = next((g[i + 1] for i, x in enumerate(g[:-1]) if x.lower() == "/c"), ""); at = next((g[i + 1] for i, x in enumerate(g[:-1]) if x.lower() == "/p"), "."); m = next((g[i + 1] for i, x in enumerate(g[:-1]) if x.lower() == "/m"), "*")
            if re.search(r"(?i)\b(del|erase|rd|rmdir)\b", k): out.append((f"{at} ({m})", path(at).rstrip("/") + "/" + m, True, here, True))
            continue
        if name == "cmd":
            k = next((i for i, x in enumerate(g) if re.fullmatch(r"(?i)/{1,2}[ck]", x)), None)
            if k is not None: out += deletes(g[k + 1] if len(g) == k + 2 else " ".join(f'"{x}"' if " " in x else x for x in g[k + 1:]), here or cwd, depth + 1)
            continue
        if name in ("powershell", "pwsh"):
            k = next((i for i, x in enumerate(g) if re.fullmatch(r"(?i)-c(o(m(m(a(nd?)?)?)?)?)?", x)), None)
            rest = g[k + 1:] if k is not None else g if len(g) == 1 and " " in g[0] else []
            if rest: out += deletes(rest[0] if len(rest) == 1 else " ".join(f'"{x}"' if " " in x else x for x in rest), here or cwd, depth + 1)
            continue
        low = [x.lower() for x in g]
        if name == "clear-recyclebin" and "-whatif" not in low: out.append(("the recycle bin", "~/.Trash", True, here, False)); continue
        if name == "format-volume" and "-whatif" not in low: out.append(("a whole disk", "/", True, here, False)); continue
        power = name in ("remove-item", "ri") or name in ("rm", "rmdir", "rd", "del", "erase") and any(re.fullmatch(r"-(rec(u(r(s(e)?)?)?)?|fo(r(c(e)?)?)?|literalpath|path|whatif|erroraction|ea)", x) for x in low)
        if power:
            paths, on, val = _options(g)
            if "-whatif" in on or "-whatif:$true" in on: continue
            deep, pat = any(x.startswith("-r") for x in on), (val.get("-include") or val.get("-filter") or [""])[0]
            if not paths and piped:                                  # what the pipe hands over
                b = n - 1
                while b > 0 and S[b][1] and S[b][0][0].lower() not in LISTS: b -= 1
                src = [fill(w) for w in S[b][0]]
                if src[0].lower() not in LISTS: continue
                paths, on2, val2 = _options(src[1:]); pat = (val2.get("-filter") or val2.get("-include") or [""])[0]; deep = deep or any(x.startswith("-r") or x == "-s" for x in on2); paths = paths or ["."]
                if not pat: paths = [x if re.search(r"[*?]", x) or src[0].lower() in ("get-item", "gi") else x.rstrip("/\\") + "/*" for x in paths]
            for p in paths: out.append((p + (f" ({pat})" if pat else ""), path(p if not pat else p.rstrip("/\\*") + "/" + pat), deep, here, bool(pat) and deep))
        elif name in ("del", "erase") or name in ("rd", "rmdir") and any(re.match(r"/{1,2}s", x) for x in low):
            sw = "".join(low[i] for i in range(len(low)) if re.fullmatch(r"(/{1,2}(?:[sqfp]|a[:a-z-]*))+", low[i])); deep = "/s" in sw
            for p in g:
                if re.fullmatch(r"(?i)(/{1,2}(?:[sqfp]|a[:a-z-]*))+", p) or re.match(r"\d?>", p) or p.lower() == "nul": continue
                out.append((p, path(p), deep, here, name in ("del", "erase") and deep and "*" in p))
    return [x for x in out if x[1].rstrip("/") not in made]


CALM = {"cd", "chdir", "set-location", "pushd", "popd", "pop-location", "push-location", "sl", "test-path", "if", "echo", "write-host", "write-output", "mkdir", "md", "new-item", "ni", "out-null", "get-childitem", "gci", "dir", "ls", "get-item", "gi", "where-object", "?", "exist", "not", "timeout", "start-sleep", "rem", "else", "true", "measure-object", "select-object"}
GONE = {"remove-item", "ri", "rm", "rd", "rmdir", "del", "erase"}


def understood(text: str, depth: int = 0) -> bool:
    """Every statement is a delete or something that only looks, prints or moves between folders. The path rules then know all there is to know."""
    if depth > 3 or not HINT.search(text) or re.search(r"\$\(|<\(|\biex\b|invoke-|>\s*[^&\s]", re.sub(r"(?i)\d?>\s*(nul|\$null|/dev/null)", "", text), re.I): return False
    some = False
    try: S = split(text, True)
    except ValueError: return False
    for w, _ in S:
        if len(w) > 2 and w[0].startswith("$") and w[1] == "=": continue
        n = re.sub(r"\.exe$", "", w[0].lower()); g = w[1:]
        if n in ("powershell", "pwsh", "cmd"):
            k = next((i for i, x in enumerate(g) if re.fullmatch(r"(?i)-c(o(m(m(a(nd?)?)?)?)?)?|/{1,2}c", x)), None)
            if k is None or not understood(g[k + 1] if len(g) == k + 2 else " ".join(g[k + 1:]), depth + 1): return False
            some = True
        elif n in GONE: some = True
        elif n == "if" and any(x.lower() in GONE for x in g): some = True
        elif n not in CALM: return False
    return some


def is_build(p: str, cwd: str | None, pattern: bool) -> bool:
    """Build output or a cache, named relative to a project or inside one; the same name at the top of a disk or in a home folder is not."""
    from fnmatch import fnmatch
    parts = [x for x in p.split("/") if x not in ("", ".", "*")]
    if not parts or ".." in parts or re.search(r"[$%]", parts[0]) or p.startswith("~") or p.startswith("/") and not (cwd and p.startswith(cwd.rstrip("/") + "/")): return False
    return any(fnmatch(x.lower(), b) for x in (parts[-1:] if pattern else parts) for b in BUILD)
