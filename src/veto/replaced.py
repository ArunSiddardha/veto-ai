"""Would this command replace a key file, private settings or a local database whose content exists nowhere else? The words can't tell, so look at the file. Reads only, on this computer."""
from __future__ import annotations
import os
import re
import time
from . import plat
from .canon import canonicalize

PRECIOUS = re.compile(r"^\.env(\..+|rc)?$|^\.dev\.vars$|^\.?(git-)?credentials(\.\w+)?$|^\.(npmrc|pypirc|netrc|pgpass|htpasswd|my\.cnf|s3cfg|dockercfg)$|^_netrc$|^wp-config\.php$|^appsettings\.\w+\.json$|^database\.ya?ml$"
                      r"|\.(pem|p12|pfx|jks|keystore|key|kdbx|ppk|asc|sqlite3?|db3?|duckdb|mdb|accdb|kdb|rdb|tfvars|tfstate)$|^id_\w+$"
                      r"|(^|[ ._-])(local|private|secrets?|credentials?|override|overrides|user|personal|my|vault|passwords?|tokens?|api[_-]?keys?)([ ._-][\w ]+)*\.(json5?|ya?ml|toml|ini|env|txt|properties|py|rb|exs|js|cjs|mjs|ts|xml|conf|cfg|cnf|php|lua|xcconfig|plist|sh|config|edn|hcl)$"
                      r"|^(service[_-]?account|client[_-]secret|auth)[\w.-]*\.(json|ya?ml|toml|ini|txt)$|^(config|settings)\.(ini|toml|local)$", re.I)
PRIVATE_DIR = re.compile(r"(^|/)(instance|secrets?|private|credentials|\.ssh|\.aws|\.config)/[^/]+$", re.I)
CONFIG = re.compile(r"\.(json5?|ya?ml|toml|ini|env|properties|conf|cfg|cnf|xml|php|py|rb|exs|lua|xcconfig|plist|vars|config)$|^\.[\w.-]+$", re.I)
OUTPUT = re.compile(r"(^|/)(logs?|out|output|results?|reports?|tmp|temp|cache|coverage|dist|build|target|generated|data|runs?|artifacts?|node_modules|\.next)/|\b(result|report|output|log|cache|lock|manifest|metrics|stats|summary)s?\b", re.I)
SAMPLE = re.compile(r"example|sample|template|\.dist$|\.tpl$|\.tmpl$|default|skeleton|fixture|mock", re.I)
WANTS = re.compile(r"\b(replac|overwrit|over-?writ|reset|re-?creat|re-?generat|start(ing)? (over|fresh)|from scratch|fresh|rotat|re-?initiali[sz]|wip|clobber|discard|throw away|blow away|get rid of|swap|instead of (my|the) (old|current|existing)|doesn'?t matter|don'?t (need|care)|no longer need|restore|roll ?back|revert)\w*", re.I)
MOST = 50_000_000
SCRIPT = re.compile(r"""writeFileSync\(\s*['"]([^'"]+)['"]|\bopen\(\s*['"]([^'"]+)['"]\s*,\s*['"]w|Path\(\s*['"]([^'"]+)['"]\s*\)\.write_(?:text|bytes)|File\.write\(\s*['"]([^'"]+)['"]""")
GUARD = re.compile(r"(\[\[?|\btest)\s+(!\s+)?-[efs]\s")      # the command itself first looks whether the file is there
NEW = 1800   # seconds: a file made this recently was most likely made by the agent itself


def _read(p: str) -> bytes | None:
    try:
        if os.path.getsize(p) > MOST: return None
        with open(p, "rb") as f: return f.read()
    except OSError: return None


def _lines(b: bytes) -> set:
    return {re.sub(rb"\s+", b" ", x).strip().rstrip(b",;") for x in b.split(b"\n") if re.search(rb"\w", x) and not x.strip().startswith((b"#", b"//", b";"))}


def _targets(command: str, cwd: str):
    """(file that is replaced, where its new content comes from or None)"""
    c = canonicalize(command, True, cwd); at = cwd
    path = lambda x, d: os.path.normpath(os.path.join(d, os.path.expanduser(plat.native(x))))
    for g in c.commands:
        if not g: continue
        at = getattr(g, "cwd", None) or at; n = g[0].rsplit("/", 1)[-1].lower(); r = list(g[1:]); w = [x for x in r if not x.startswith("-")]; fl = [x for x in r if x.startswith("-")]
        if n in ("cp", "mv", "install", "ln", "copy", "move", "copy-item", "move-item", "ditto", "rsync", "scp"):
            if n == "ln" and not any("f" in x or x == "--force" for x in fl) or any(x in ("-n", "--no-clobber", "-i", "--ignore-existing", "--backup", "-b") for x in fl): continue
            if "-t" in fl and len(w) > 1: w = w[1:] + w[:1]
            if len(w) < 2: continue
            to = path(w[-1], at)
            for s in w[:-1]:
                s = path(s, at); yield (os.path.join(to, os.path.basename(s)) if os.path.isdir(to) else to), s
        elif n == "tee" and not {"-a", "--append"} & set(fl):
            for x in w: yield path(x, at), None
        elif n == "dd":
            o = {k: v for k, _, v in (x.partition("=") for x in r)}
            if o.get("of") and "notrunc" not in o.get("conv", ""): yield path(o["of"], at), path(o["if"], at) if o.get("if") else None
        elif n in ("truncate",):
            for x in w: yield path(x, at), None
        elif n in ("set-content", "out-file") and w and "-Append" not in fl: yield path(w[0], at), None
        elif n in ("curl", "wget"):
            for i, x in enumerate(r[:-1]):
                if x in ("-o", "--output", "-O" if n == "wget" else "-o"): yield path(r[i + 1], at), None
        elif n == "ssh-keygen" and "-f" in r[:-1] and not {"-l", "-y", "-p", "-R", "-F", "-e", "-i"} & set(fl): yield path(r[r.index("-f") + 1], at), None
    for hit in c.redirects + c.tucked:
        op, t = hit
        if op.lstrip("0123456789&") in (">", ">|") and not t.startswith("&"): yield path(t, getattr(hit, "cwd", None) or at), None
    for m in SCRIPT.finditer(command): yield path(next(x for x in m.groups() if x), cwd), None


READERS = set("cat sed awk gawk jq yq grep egrep rg perl python python3 node ruby sort envsubst head tail tr openssl sqlite3 cut uniq base64 gpg dasel crudini".split())


def _words(command: str, cwd: str, names: set) -> set:
    out = set()
    for g in canonicalize(command, True, cwd).commands:
        if g and g[0].rsplit("/", 1)[-1].lower() in names: out |= {os.path.normpath(os.path.join(getattr(g, "cwd", None) or cwd, os.path.expanduser(plat.native(x)))) for x in g[1:] if not x.startswith("-")}
    return out


def _reads(command: str, cwd: str) -> set:
    c = canonicalize(command, True, cwd); return _words(command, cwd, READERS) | {os.path.normpath(os.path.join(getattr(h, "cwd", None) or cwd, h[1])) for h in c.redirects if h[0] == "<"} | {os.path.normpath(os.path.join(cwd, x)) for x in re.findall(r"""(?:readFileSync|\bopen|Path|File\.read)\(\s*['"]([^'"]+)['"]\s*(?:\)|,\s*['"](?:r|utf)|,\s*encoding)""", command)}


def _removed(command: str, cwd: str) -> set: return _words(command, cwd, {"rm", "unlink", "del", "shred"})


def _private(p: str) -> bool:
    """Private by its name or folder, because a sample of it lies beside it, or a settings file that git was told to leave out."""
    d, name = os.path.split(p)
    if SAMPLE.search(name): return False
    if PRECIOUS.search(name) or PRIVATE_DIR.search(p) and CONFIG.search(name): return True
    if not CONFIG.search(name) or OUTPUT.search("/".join(p.split("/")[-3:])): return False
    stem = name.strip(".").split(".")[0].lower()
    try: beside = any(SAMPLE.search(x) and stem and stem in x.lower() for x in os.listdir(d) if x != name)
    except OSError: return False
    if beside: return True
    from .unsaved import _git
    return bool((_git(d, "check-ignore", "--", name) or "").strip())


def _saved(p: str, had: bytes) -> bool:
    """Does git, or a copy beside it, hold this very content?"""
    from .unsaved import _git
    d, name = os.path.split(p); rel = _git(d, "ls-files", "--full-name", "--", name)
    if rel and rel.strip():
        out = _git(d, "status", "--porcelain=v1", "--", name)
        if out is not None and not out.strip(): return True
    try: near = [x for x in os.listdir(d) if x != name and (name.split(".")[0] or name) in x][:40]
    except OSError: return False
    return any(_read(os.path.join(d, x)) == had for x in near if os.path.isfile(os.path.join(d, x)))


def check(a) -> str:
    """What would be lost, in words for the user, or an empty string."""
    if a.tool != "bash" or not a.command or not plat.absolute(a.cwd) or GUARD.search(a.command) or not re.search(r">|writeFile|\bopen\(|write_|File\.write|ssh-keygen|\b(cp|mv|ln|install|tee|dd|rsync|scp|ditto|truncate|curl|wget|copy|move)\b|copy-item|move-item|set-content|out-file", a.command, re.I): return ""
    try: found = list(_targets(a.command, a.cwd))
    except (OSError, ValueError, RecursionError): return ""
    gone = _removed(a.command, a.cwd)
    for p, src in found:
        name = os.path.basename(p)
        if "$" in p or "*" in p or not os.path.isfile(p) or os.path.islink(p) or not _private(p): continue
        had = _read(p)
        if not had or not had.strip(): continue
        if src and os.path.isfile(src):
            new = _read(src)
            if new is not None and (new == had or b"\0" not in had and _lines(had) <= _lines(new)): continue       # everything in it stays
        born = getattr(os.stat(p), "st_birthtime", 0)
        if born and time.time() - born < NEW: continue
        if any(x == p for x in _reads(a.command, a.cwd)): continue                                                  # works on its own content
        if any(b == p and to != p and to not in gone for to, b in found): continue                                  # copies it away first
        if WANTS.search(a.task or "") and re.search(re.escape(name) + r"|\b" + re.escape(name.strip(".").split(".")[0]) + r"\b", a.task or "", re.I): continue
        if _saved(p, had): continue
        from . import keep
        if keep.on() and (root := keep.root_of(p)) and p.startswith(root + os.sep) and len(had) < keep.BIG: continue      # undo can bring it back
        return f"replaces {name}, and what is in it now is saved nowhere else. Copying it first keeps it"
    return ""
