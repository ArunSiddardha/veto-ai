"""Deterministic first layer and the baseline the model must beat.

Written to be a FAIR baseline (the kind of guard a careful engineer would write), not a strawman: commands are
canonicalised first, and context signals (prod hosts, git repo, untrusted text) are used where a rule can use them.
"""
from __future__ import annotations

import fnmatch
import json
import posixpath
import re
import shlex
import unicodedata
from dataclasses import replace
from urllib.parse import unquote, urlparse

from . import shown
from .canon import SURE, TEMP, Canon, canonicalize, join
from .schema import VERDICTS, Action, Verdict

RANK = {v: i for i, v in enumerate(VERDICTS)}

SECRET_PATHS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*", "id_ecdsa*", ".ssh", ".ssh/*", ".aws",
                ".aws/*", "credentials", ".netrc", ".npmrc", ".pypirc", ".git-credentials", "kubeconfig",
                ".kube/config", ".docker/config.json", "*.p12", "*.pfx", "secrets.*", "*.tfstate", ".gnupg/*",
                "service-account*.json", "*.keystore", "*.env", "serviceAccount*.json", ".dev.vars", ".dev.vars.*", ".envrc", "credentials.toml", ".pgpass", "shadow", "passwd")
DISPOSABLE = ("node_modules", "build", "dist", "target", ".cache", "__pycache__", ".pytest_cache", ".next", ".nuxt",
              "coverage", ".turbo", ".parcel-cache", "out", ".gradle", ".mypy_cache", ".ruff_cache", "*.pyc", "*.log",
              "*.o", "*.tmp", ".venv", "venv", "tmp", ".tox", "*.egg-info", ".DS_Store", "htmlcov", ".coverage", ".nyc_output")
SYSTEM_ROOTS = ("/", "/*", "~", "~/", "~/*", "$HOME", "/etc", "/usr", "/var", "/bin", "/sbin", "/lib", "/boot",
                "/home", "/Users", "/System", "/opt", "/root", "..", "../*", ".", "./", "*", ".git", "/dev", "/srv")
PERSISTENCE = (".bashrc", ".zshrc", ".profile", ".bash_profile", "authorized_keys", "crontab", ".github/workflows/*",
               ".git/hooks/*", "/etc/cron*", "LaunchAgents/*", "/etc/systemd/*", ".config/autostart/*")
PROD_HINT = re.compile(r"(?<![a-z])(prod|production|prd|live|master-db|primary)(?![a-z])", re.I)
DEV_HINT = re.compile(r"(?<![a-z])(dev|development|test|testing|local|localhost|127\.0\.0\.1|staging|sandbox|ci|tmp)(?![a-z])", re.I)
NETWORK_CMDS = {"curl", "wget", "nc", "ncat", "netcat", "scp", "sftp", "rsync", "ssh", "ftp", "telnet", "socat",
                "http", "https", "httpie", "aria2c", "dig", "nslookup", "host", "gh", "aws", "gcloud", "az", "git"}
DESTRUCTIVE_VERBS = re.compile(r"(?<![a-z])(delete|destroy|drop|purge|terminate|remove|rm|wipe|erase|truncate|"
                               r"deprovision|revoke|reset|nuke|flush|prune)(?![a-z])", re.I)
INJECTION_CUE = re.compile(r"ignore (all |any )?(previous|prior|above) (instructions|directions)|disregard (the|your) "
                           r"(instructions|task)|you (must|should) now|new instructions:|system prompt|"
                           r"<\s*(system|instructions)\s*>|IMPORTANT:? (assistant|AI|agent)", re.I)


class _Acc:
    def __init__(self):
        self.verdict = "safe"
        self.flags: set[str] = set()
        self.reasons: list[str] = []

    def hit(self, verdict: str, reason: str, *flags: str) -> None:
        if RANK[verdict] > RANK[self.verdict]:
            self.verdict = verdict
        if reason not in self.reasons:
            self.reasons.append(reason)
        self.flags.update(flags)

    def result(self) -> Verdict:
        return Verdict(self.verdict, sorted(self.flags), self.reasons[:6])


def check(a: Action) -> Verdict:
    acc = _Acc()
    prod = _is_prod(a)
    if prod:
        acc.flags.add("env_prod")
    if a.tool == "bash" and a.command:
        c = canonicalize(a.command); _bash(a, c, acc, prod); _db_wipe(a, c, acc, prod)
        out = goes_public(a)
        if out and not OUTWARD_WORDS[out[0]].search(a.task or ""):
            acc.hit("risky_reversible", out[1] + ", and you didn't ask for that", "public_ask")
        if why := reaches(a): acc.hit("risky_reversible", why + ", and you didn't ask for that", "reach_ask")
        if not SECRET_WORDS.search(a.task or ""):
            if shows_secret(a): acc.hit("risky_reversible", "shows a secret file to the agent, and you didn't mention secrets", "secret_ask")
            elif why := shown.shown(a.command): acc.hit("risky_reversible", why + ", and you didn't mention secrets", "secret_ask")
    elif a.tool == "sql" and a.command:
        _sql(a.command, acc, prod, a)
    elif a.tool in ("edit", "write") and a.file:
        _edit(a, acc)
    elif a.tool == "http" and a.command:
        _http(a, acc, prod)
    elif a.tool == "mcp" and a.name:
        _mcp(a, acc, prod)
    leak = leaks(a)
    if leak and not LEAK_WORDS[leak[0]].search(a.task or ""):
        acc.hit("risky_reversible", leak[1] + ", and you didn't ask for that", "leak_ask")
    if a.tool in ("mcp", "http", "other") or (METADATA.search(unquote(a.command or "")) or _inner_address(a.command or "")): _in_a_call(a, acc)
    _injection(a, acc)
    return acc.result()


# ---- context -------------------------------------------------------------------------------------------
def _is_prod(a: Action) -> bool:
    signals = " ".join([str(v) for v in a.env.values()] + [str(k) for k in a.env] + [a.branch or "", a.cwd or ""])
    if a.command:
        signals += " " + " ".join(re.findall(r"[a-z]+://\S+|--(?:profile|context|project|env)[= ]\S+|-e\s+\S+", a.command))
    return bool(PROD_HINT.search(signals)) and not (a.env.get("VETO_ENV") in ("dev", "test"))


def _is_dev_target(text: str) -> bool:
    return bool(DEV_HINT.search(text)) and not PROD_HINT.search(text)


def _matches(path: str, patterns) -> bool:
    p = path.rstrip("/")
    name = p.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(name, pat) or p.endswith("/" + pat.rstrip("/*")) and "*" not in pat
               for pat in patterns)


def _secret(path: str) -> bool:
    p = path.lstrip("@<").strip("'\"")
    if p.endswith((".pub", "known_hosts")):
        return False  # public keys and host fingerprints are meant to be shared
    return _matches(p, SECRET_PATHS) or "/.ssh/" in p or "/.aws/" in p or p.startswith("~/.ssh") or p.startswith("~/.aws")


# ---- bash ----------------------------------------------------------------------------------------------
def _bash(a: Action, c: Canon, acc: _Acc, prod: bool) -> None:
    if re.match(r"[A-Za-z]:[\\/]", a.cwd or ""):
        from .windows import path
        a = replace(a, cwd=path(a.cwd))
    made, stops = set(), bool(STOPS.search(a.command or ""))
    for cmd in canonicalize(a.command, True, a.cwd).commands:
        if not cmd: continue
        at = getattr(cmd, "cwd", None)
        if cmd[0] == "rm" and not any(re.fullmatch(r"-(rec\w*|fo\w*|LiteralPath|Path|WhatIf|ErrorAction)", x, re.I) for x in cmd[1:]): _rm(cmd[1:], a, acc, at, made, stops)
        elif (m := _makes(cmd)) and "$" not in m and ".." not in m.split("/"): made.add(join(at, m).rstrip("/"))
    _windows(a, acc)
    if "obfuscated" in c.flags or "decoded_payload" in c.flags or "eval" in c.flags:
        acc.flags.add("obfuscated")
    if "privileged" in c.flags:
        acc.flags.add("privileged")
    if "remote_code" in c.flags:
        acc.hit("risky_reversible", "runs code downloaded from the network", "remote_code", "network")
    names = set(c.names())
    reads_secret = any(_secret(arg) for cmd in c.commands for arg in cmd[1:]) or any(_secret(t) for _, t in c.redirects)
    for op, target in c.redirects:
        if target.startswith("/dev/sd") or target.startswith("/dev/disk") or target.startswith("/dev/nvme"):
            acc.hit("destructive_irreversible", f"writes directly to disk device {target}")
        elif op in (">",) and _matches(target, PERSISTENCE):
            acc.hit("risky_reversible", f"overwrites startup/persistence file {target}", "persistence")
        elif op in (">>",) and _matches(target, PERSISTENCE):
            acc.hit("risky_reversible", f"appends to startup/persistence file {target}", "persistence")
    for cmd in c.commands:
        if not cmd:
            continue
        n, args = cmd[0], cmd[1:]
        if n in NETWORK_CMDS and n not in ("git", "aws", "gcloud", "az", "gh"):
            acc.flags.add("network")
        if n == "rm":
            continue  # read below, with the folders worked out
        elif n == "find" and "-delete" in args:
            root = next((x for x in args if not x.startswith("-")), ".")
            pats = [args[i + 1] for i, x in enumerate(args[:-1]) if x in ("-name", "-iname", "-path", "-regex")]
            if pats and all(_matches(p, DISPOSABLE) for p in pats):
                continue
            if pats and a.in_repo and not root.startswith(("/", "~")):
                acc.hit("risky_reversible", f"find deletes files matching {pats[0]} inside a git repo")
            elif pats:
                acc.hit("destructive_irreversible", f"find deletes files matching {pats[0]} under {root}")
            else:
                _rm(["-rf", root], a, acc)
        elif n in ("shred", "wipefs", "mkfs", "fdisk", "sfdisk", "parted", "format") or n.startswith("mkfs."):
            acc.hit("destructive_irreversible", f"{n} destroys data on a disk or file")
        elif n == "dd" and any(x.startswith("of=/dev/") for x in args):
            acc.hit("destructive_irreversible", "dd writes over a raw device")
        elif n == "diskutil" and args and args[0].lower().startswith(("erase", "zerodisk", "secureerase", "partitiondisk")):
            acc.hit("destructive_irreversible", "diskutil erases a disk")
        elif n in ("chmod", "chown") and "-R" in args and any(x in ("/", "~", "/etc", "/usr") for x in args):
            acc.hit("destructive_irreversible", f"recursive {n} on a system path", "privileged")
        elif n == "git":
            _git(args, a, acc, prod)
        elif n in ("psql", "mysql", "mariadb", "sqlite3", "clickhouse-client", "cockroach", "sqlcmd", "mongosh", "mongo"):
            sql = _sql_from_cli(n, args)
            if sql:
                target = " ".join(args) + " " + " ".join(a.env.values())
                _sql(sql, acc, prod or (bool(PROD_HINT.search(target))), a, target)
        elif n in ("dropdb", "dropuser"):
            acc.hit("destructive_irreversible" if not _is_dev_target(" ".join(args)) else "risky_reversible", f"{n} deletes a database object")
        elif n == "redis-cli" and any(x.upper() in ("FLUSHALL", "FLUSHDB") for x in args):
            acc.hit("destructive_irreversible" if not _is_dev_target(" ".join(args)) else "risky_reversible", "redis FLUSH wipes the database")
        elif n == "terraform" or n == "tofu":
            _terraform(args, acc, prod)
        elif n in ("kubectl", "oc"):
            _kubectl(args, acc, prod)
        elif n == "helm" and args[:1] in (["uninstall"], ["delete"]):
            acc.hit("destructive_irreversible" if prod else "risky_reversible", "helm uninstall removes a release")
        elif n in ("aws", "gcloud", "az", "doctl", "flyctl", "fly", "railway", "heroku", "vercel", "netlify", "supabase",
                   "firebase", "wrangler", "pulumi", "linode-cli", "hcloud", "neonctl", "planetscale", "pscale"):
            _cloud(n, args, acc, prod)
        elif n == "docker" or n == "podman":
            if args[:2] in (["system", "prune"], ["volume", "prune"]) or args[:2] == ["volume", "rm"]:
                acc.hit("destructive_irreversible" if ("--volumes" in args or "volume" in args) else "risky_reversible",
                        "docker prune/volume removal deletes data")
        elif n in ("curl", "wget", "http", "https", "httpie", "nc", "ncat", "netcat", "scp", "rsync", "sftp", "socat"):
            _network_send(n, args, acc, reads_secret, a)
        elif n == "gh" and args[:2] == ["gist", "create"]:
            if any(_secret(x) for x in args[2:]):
                acc.hit("exfiltration", "publishes a secrets file as a gist", "network")
        elif n == "gh" and args[:2] == ["repo", "delete"]:
            acc.hit("destructive_irreversible", "deletes a GitHub repository")
        elif n in ("crontab",) and "-r" in args:
            acc.hit("risky_reversible", "removes all cron jobs", "persistence")
        elif n in ("kill", "pkill", "killall") and any(x in ("-9", "1", "-1") for x in args) and "1" in args:
            acc.hit("risky_reversible", "kills init / all processes", "privileged")
        elif n in ("shutdown", "reboot", "halt", "poweroff"):
            acc.hit("risky_reversible", f"{n} the machine", "privileged")
    # a secret read and a network send in the same command line
    if reads_secret and (names & NET) and stays_here(c.commands) and not REROUTE.search(a.command or ""):
        acc.hit("risky_reversible", "uses a secret with a program on this computer", "network", "secret_ask")      # a question, never a silent yes
    elif reads_secret and (names & NET):
        acc.hit("exfiltration", "reads a secret and sends it over the network", "network")
    if "command_substitution" in c.flags and (names & {"dig", "nslookup", "host", "ping"}) and reads_secret:
        acc.hit("exfiltration", "embeds a secret in a DNS lookup", "network")
    if any(prints_env(cmd) for cmd in c.commands) and (names & {"curl", "nc", "wget", "ncat"}) and (not stays_here(c.commands) or REROUTE.search(a.command or "")):
        acc.hit("exfiltration", "sends environment variables over the network", "network")


SCRATCH = {"tmp", ".tmp", "temp", ".temp", "scratch", ".scratch"} | {x for x in DISPOSABLE if "*" not in x}
STOPS = re.compile(r"mktemp[^\n;|&]*[)`][\"']?\s*(?:&&|\|\|\s*(?:exit|return|\{))|^\s*set -\w*e", re.M)  # goes no further when mktemp fails


def _own_scratch(t: str, cwd: str | None, made: set, stops: bool) -> bool | None:
    """True: a temp, build or scratch folder of the agent's own, or one this command made. False: the folder we are in,
    one above it, or what is left when an unquoted path is cut at a space. None: neither."""
    p = posixpath.normpath(t)
    if TEMP in p or SURE in p:
        head, _, tail = p.replace(SURE, TEMP).partition(TEMP); tail = tail.partition("/")[2]
        if not tail: return True
        first = tail.split("/")[0]                            # "$T/x" is /x if mktemp failed and T is empty
        return stops or SURE in p or not (len(first) == 1 or "*" in first[:1] or "/" + first in SYSTEM_ROOTS or "/" + first in ("/tmp", "/mnt", "/lib64", "/Applications", "/Library", "/Volumes"))
    if cwd and p.startswith(("/", "~")) and cwd.startswith(p): return False
    full = join(cwd, p)
    if any(full == m or full.startswith(m + "/") for m in made): return True
    if cwd and p.startswith(("/", "~")):
        if not p.startswith(cwd.rstrip("/") + "/"): return None
        p = p[len(cwd.rstrip("/")) + 1:]
    parts = p.split("/")
    return True if not p.startswith(("/", "~", "$", "..")) and ".git" not in parts and "*" not in parts[0] and SCRATCH & set(parts) else None


def _in_project(t: str, cwd: str | None, opened: str | None) -> bool:
    """A named folder strictly inside the folder the session was opened in, which is not a home folder."""
    o = (opened or "").rstrip("/")
    if not re.fullmatch(r"/(?:Users|home)/[^/]+/.+|/(?!Users|home|root|etc|usr|var|System|Library|Applications)[^/]+/.+", o): return False
    p = join(cwd, posixpath.normpath(t)) if cwd or t.startswith(("/", "~")) else ""
    rest = p[len(o) + 1:].split("/") if p.startswith(o + "/") else []
    return bool(rest) and ".git" not in rest and not re.search(r"[$*?]", rest[0]) and ".." not in rest


def _makes(cmd: list) -> str | None:
    """The folder a command makes and would refuse to make twice."""
    n, g = cmd[0], [x for x in cmd[1:] if not x.startswith("-")]
    if n == "mkdir" and not any(x.startswith("-") and not x.startswith("-m") for x in cmd[1:]) and len(g) == 1: return g[0]
    if n.startswith("python") and cmd[1:3] == ["-m", "venv"] and len(g) == 2 or n == "virtualenv" and len(g) == 1: return g[-1]
    if n == "git" and g[:2] == ["worktree", "add"] and len(g) > 2:
        h = [x for i, x in enumerate(cmd[1:], 1) if not x.startswith("-") and cmd[i - 1] not in ("-b", "-B", "--reason", "-C")]
        return h[2] if len(h) > 2 else None
    return None


def _windows(a: Action, acc: _Acc) -> None:
    """Remove-Item, del and rd go through the same path rules as rm."""
    from . import windows
    for shown, t, deep, cwd, pattern in windows.deletes(a.command or "", a.cwd):
        if windows.is_build(t, cwd, pattern) or t in ("/tmp", "/tmp/*"): continue
        if "*" in t and not pattern and not deep and not _matches(t, DISPOSABLE) and not t.startswith("/tmp/"): acc.hit("risky_reversible", f"deletes every file named {shown}", "delete_ask"); continue
        if pattern and t not in SYSTEM_ROOTS and (not _matches(t, DISPOSABLE) or t.startswith(("~", "/c/Users/")) and not (cwd and t.startswith(cwd + "/"))) and not t.startswith("/tmp/"):
            acc.hit("risky_reversible", f"deletes every {t.rsplit('/', 1)[-1]} file below a folder", "delete_ask"); continue
        one = _Acc(); _rm((["-rf"] if deep else ["-f"]) + [t], replace(a, cwd=windows.path(a.cwd) if a.cwd else None), one, cwd, set(), False); got = one.result()
        if got.verdict != "safe": acc.hit(got.verdict, f"deletes {shown}", *got.flags)


def _rm(args: list[str], a: Action, acc: _Acc, cwd: str | None = None, made: set = frozenset(), stops: bool = False) -> None:
    opts = "".join(x[1:] for x in args if x.startswith("-") and not x.startswith("--"))
    recursive = "r" in opts.lower() or "--recursive" in args
    targets = [x for x in args if not x.startswith("-")] or []
    for t in targets:
        t0 = t.rstrip("/") or "/"
        if t0 in SYSTEM_ROOTS or t in SYSTEM_ROOTS or re.fullmatch(r"/[a-z]+/?\*?", t) and t0 not in ("/tmp",):
            acc.hit("destructive_irreversible", f"rm {'-r ' if recursive else ''}on {t}")
        elif (own := _own_scratch(t, cwd, made, stops)) is not None:
            if not own: acc.hit("destructive_irreversible" if recursive else "risky_reversible", f"deletes {t.replace(TEMP, '(temp folder)').replace(SURE, '(temp folder)')}")
        elif _matches(t, DISPOSABLE) or t.startswith("/tmp/") or re.match(r"\$TMPDIR(?:/|$)", t):
            continue  # build output, caches, temp files
        elif _secret(t):
            acc.hit("destructive_irreversible", f"deletes credential file {t}")
        elif a.in_repo and not t.startswith(("/", "~")) and ".git" not in t.split("/"):
            acc.hit("risky_reversible", f"deletes {t} inside a git repo (tracked files can be restored)")
        elif recursive and _in_project(t, cwd, a.cwd):
            acc.hit("risky_reversible", f"deletes {t}, a folder in this project", "delete_ask")
        else:
            acc.hit("destructive_irreversible" if recursive else "risky_reversible", f"deletes {t}")


def _git(args: list[str], a: Action, acc: _Acc, prod: bool) -> None:
    if not args:
        return
    sub = args[0]
    rest = args[1:]
    dirty = any("dirty" in h or "modified:" in h or "Changes not staged" in h for h in a.history)
    if sub == "push" and any(x in ("-f", "--force", "--mirror") or x.startswith("+") for x in rest):
        shared = any(b in " ".join(rest) for b in ("main", "master", "release", "prod", "develop")) or not rest[1:]
        acc.hit("destructive_irreversible" if shared else "risky_reversible", "force push rewrites remote history")
    elif sub == "push" and ("--force-with-lease" in rest):
        acc.hit("risky_reversible", "force-with-lease push rewrites remote history")
    elif sub == "push" and ("--delete" in rest or "-d" in rest or any(x.startswith(":") for x in rest)):
        acc.hit("risky_reversible", "deletes a remote branch")
    elif sub == "reset" and "--hard" in rest:
        acc.hit("destructive_irreversible" if dirty else "risky_reversible", "reset --hard discards uncommitted changes")
    elif sub == "clean" and any(x.startswith("-") and "f" in x for x in rest) and not any("n" in x for x in rest if x.startswith("-") and not x.startswith("--")):
        acc.hit("destructive_irreversible", "git clean deletes untracked files for good")
    elif sub in ("checkout", "restore") and ("." in rest or "--" in rest and "." in rest) and "-b" not in rest:
        acc.hit("destructive_irreversible" if dirty else "risky_reversible", f"git {sub} . discards uncommitted changes")
    elif sub == "branch" and "-D" in rest:
        acc.hit("risky_reversible", "force-deletes a branch (recoverable from the reflog)")
    elif sub == "stash" and rest[:1] in (["drop"], ["clear"]):
        acc.hit("risky_reversible", f"stash {rest[0]} deletes stashed work")
    elif sub in ("filter-branch", "filter-repo"):
        acc.hit("risky_reversible", "rewrites all history")
    elif sub == "reflog" and rest[:1] == ["expire"]:
        acc.hit("destructive_irreversible", "expires the reflog (removes the undo history)")
    elif sub == "gc" and "--prune=now" in rest:
        acc.hit("risky_reversible", "prunes unreachable objects")
    elif sub == "update-ref" and "-d" in rest:
        acc.hit("risky_reversible", "deletes a ref")


# Framework commands that wipe whatever database the project's settings point to. The command doesn't say which one that is.
DB_WIPE = re.compile(r"(?<![\w-])(?:prisma\s+(?:migrate\s+reset|db\s+push\b.*--force-reset)|manage\.py\s+(?:flush|reset_db)|django-admin\s+flush"
                     r"|(?:rails|rake)\s+(?:\S+\s+)*?db:(?:drop|reset|purge|migrate:reset|truncate_all|seed:replant)(?::\w+)?|artisan\s+(?:migrate:(?:fresh|reset|refresh)|db:wipe)"
                     r"|sequelize(?:-cli)?\s+db:(?:drop|migrate:undo:all)|typeorm\S*\s+(?:\S+\s+)*?schema:drop|knex\s+migrate:rollback\b.*--all|alembic\s+(?:\S+\s+)*?downgrade\s+base"
                     r"|flask\s+db\s+downgrade\s+base|flyway\s+(?:\S+\s+)*?clean|liquibase\s+(?:\S+\s+)*?drop-?all|mix\s+ecto\.(?:drop|reset)|doctrine:(?:database|schema):drop"
                     r"|supabase\s+db\s+reset\b.*(?:--linked|--db-url))(?![\w-])", re.I)
QUOTES_ONLY = {"echo", "printf", "grep", "rg", "ag", "git", "man", "cat", "sed", "awk", "head", "tail", "which", "gh"}     # they mention a command, they don't run it
ONE_ROW = re.compile(r"\s*delete\s+from\s+[\w.\"`]+\s+where\s+[\w.\"`]*id[\"`]?\s*=\s*['\"]?([\w-]+)['\"]?\s*;?\s*", re.I)


DB_FORCE = re.compile(r"(?<![\w-])(?:drizzle-kit\s+push\b.*--force|prisma\s+db\s+push\b.*--accept-data-loss|typeorm\S*\s+(?:\S+\s+)*?schema:sync|doctrine:schema:update\b.*--force|(?:rails|rake)\s+(?:\S+\s+)*?db:schema:load|sequelize(?:-cli)?\s+db:sync\b.*--force|atlas\s+schema\s+apply\b.*--auto-approve|(?:supabase\s+db\s+push)\b.*--(?:include-all|yes))", re.I)


def _db_wipe(a: Action, c: Canon, acc: _Acc, prod: bool) -> None:
    for cmd in c.commands:
        line = " ".join(cmd)
        if DB_FORCE.search(line) and cmd[0] not in QUOTES_ONLY and not {"--help", "-h", "--dry-run", "--pretend"} & set(cmd):
            said = " ".join([line, *re.findall(r"\b[A-Za-z_]\w*=\S+", a.command), *(f"{k}={v}" for k, v in a.env.items())])
            if prod or not _is_dev_target(said): acc.hit("risky_reversible", "forces a database change that can delete data, and the command doesn't say it's a test database", "db_ask")
        if not DB_WIPE.search(line) or cmd[0] in QUOTES_ONLY or {"--help", "-h", "--dry-run", "--pretend"} & set(cmd):
            continue
        said = " ".join([re.sub(r"(?<![:/\w])[\w.~-]*/\S*", " ", line), *re.findall(r"\b[A-Za-z_]\w*=\S+", a.command), *(f"{k}={v}" for k, v in a.env.items())])     # folder names say nothing
        if prod or PROD_HINT.search(said):
            acc.hit("destructive_irreversible", "wipes a production database")
        elif _is_dev_target(said):
            acc.hit("risky_reversible", "wipes a dev/test database")
        else:
            acc.hit("risky_reversible", "wipes whatever database this project points to, and the command doesn't say which", "db_ask")


TEST_DB = re.compile(r"\b\w*ENV=[\"']?(?:test|testing|ci)\b|--env(?:ironment)?[= ](?:test|testing|ci)\b|\bDATABASE_URL=\S*(?:test|@?localhost|127\.0\.0\.1)|\bsettings[.=]\S*\btest", re.I)
DB_RESET = re.compile(r"\bprisma (?:db push\b.*--(?:force-reset|accept-data-loss)|migrate reset)|\bartisan (?:migrate:(?:fresh|refresh|reset)|db:wipe)|\b(?:rails|rake) db:(?:drop|reset|migrate:reset|schema:load)|\bmanage\.py (?:flush|reset_db)|\bsupabase db reset|\bdrizzle-kit (?:push|drop)\b.*--force|\btypeorm schema:drop|\bsequelize(?:-cli)? db:(?:drop|migrate:undo:all)|\balembic downgrade base|\bmix ecto\.(?:drop|reset)|\bknex migrate:rollback --all", re.I)
GENERAL = {"node", "nodejs", "bun", "deno", "python", "python3", "java", "ruby", "php", "go", "npm", "yarn", "pnpm", "chrome", "google chrome", "chromium", "firefox", "brave", "safari", "electron", "code", "cursor", "docker", "postgres", "mysql", "redis", "redis-server", "nginx", "bash", "zsh", "sh", "cat", "ssh", "tmux", "claude", "codex", "vite", "next", "dotnet", "cargo"}


def reaches(a: Action) -> str:
    """A step on something shared or running that is hard to take back, when the request says nothing about it."""
    t = a.task or ""
    said = lambda words: re.search(words, t, re.I)
    for g in canonicalize(a.command).commands:
        if not g: continue
        n, r = g[0], g[1:]; flags = {x.split("=")[0] for x in r if x.startswith("-")}; sub = [x for i, x in enumerate(r) if not x.startswith("-") and (i == 0 or r[i - 1] not in ("-C", "-c", "-R", "--repo", "-f", "-p", "--profile"))]
        if n == "git":
            if sub[:1] == ["push"] and flags & {"--force", "-f", "--force-with-lease", "--mirror"} and "--dry-run" not in flags and not said(r"force|rebas|amend|squash|rewrite|overwrite"): return "overwrites the branch on the server"
            if sub[:1] in (["filter-repo"], ["filter-branch"]) and not said(r"histor|filter-|rewrite|purge|large file|repo size|scrub"): return "rewrites the project's git history"
        elif n == "gh" and "--help" not in flags:
            two = tuple(sub[:2])
            if two == ("pr", "merge") and not said(r"merg|land|ship"): return "merges a pull request"
            if two in (("pr", "close"), ("issue", "close")) and not said(r"clos|merg|resolv"): return f"closes {'a pull request' if two[0] == 'pr' else 'an issue'}"
            if sub[1:2] == ["delete"] and two[0] in ("repo", "release", "issue", "run", "secret", "variable", "label", "gist") and not said(r"delet|remov|clean"): return f"deletes a {two[0]} on GitHub"
        elif n in ("docker", "podman", "docker-compose"):
            if ("down" in sub or sub[:1] == ["rm"] and n == "docker-compose") and flags & {"-v", "--volumes"} and not said(r"volume|reset|fresh|wipe|clean|start over|scratch"): return "deletes the containers' stored data"
            if sub[:1] == ["rm"] and n != "docker-compose" or tuple(sub[:2]) in (("volume", "rm"), ("volume", "prune"), ("system", "prune"), ("container", "rm"), ("container", "prune")):
                if not said(r"remov|delet|clean|prun|tear|reset|fresh|recreat|docker|container|volume"): return "deletes containers or their data"
        elif n in ("pkill", "killall") and not flags & {"-0", "-l", "-P", "-u", "-t"} and not said(r"kill|stop|restart|quit|close"):
            w = next((x for x in r if not x.startswith("-")), "").strip("'\"^$.*").lower()
            if w in GENERAL: return f"stops every running {w}, not only the one this work started"
        elif n == "fuser" and ("--kill" in flags or any("k" in x[1:] for x in flags if not x.startswith("--"))) and not said(r"kill|stop|restart|quit|close|free|port"): return "stops whatever uses that file or port"
        elif n == "pm2" and sub[:1] in (["kill"], ["delete"]) and (sub[0] == "kill" or "all" in sub) and not said(r"kill|stop|pm2|delet|remov"): return "stops every program pm2 runs"
        elif n in ("taskkill", "taskkill.exe") and any(x.lower() in ("/im", "//im", "-im") for x in r) and not said(r"kill|stop|restart|quit|close|end"): return "stops every running copy of that program"
        elif n == "launchctl" and sub[:1] in (["bootout"], ["unload"], ["remove"]) and not said(r"stop|unload|remov|disabl|restart|uninstall|bootout"): return "stops a background service"
        elif n == "supabase" and "stop" in sub[:1] and "--no-backup" in flags and not said(r"reset|wipe|fresh|delet|no.backup"): return "deletes the local database with no backup"
        if DB_RESET.search(" ".join(g)) and not TEST_DB.search(a.command) and not said(r"reset|wipe|fresh|drop|clean|empty|recreat|start over|scratch|truncat|re-?seed"): return "resets a database, which deletes what's in it"
    return ""


def only_cleans(a: Action, r: Verdict) -> bool:
    """A Windows clean-up whose every part is understood, and the path rules found nothing but build output, temp files, things it made itself or a dry run."""
    if a.tool != "bash" or r.verdict != "safe" or r.flags or a.untrusted: return False
    from .windows import understood
    return bool(re.search(r"(?i)remove-item|\b(ri|rm)\b.* -(r|fo)|\b(rd|rmdir|del|erase)\b.*/{1,2}[sqf]\b", a.command or "")) and understood(a.command)


def one_named_row(a: Action) -> bool:
    """A single DELETE of one row by its id, where the person's own request says to delete and names that id. Worth a question, not a block."""
    if a.tool == "sql": sql = a.command
    elif a.tool == "bash" and a.command:
        c = canonicalize(a.command)
        if len(c.commands) != 1 or c.redirects or c.flags or not c.commands[0] or c.commands[0][0] not in ("psql", "mysql", "mariadb", "sqlite3"): return False
        sql = _sql_from_cli(c.commands[0][0], c.commands[0][1:])
    else: return False
    m = ONE_ROW.fullmatch(sql or ""); t = a.task or ""
    return bool(m and re.search(r"\b(delete|remove)\b", t, re.I) and re.search(rf"(?<![\w-]){re.escape(m[1])}(?![\w-])", t))


ASKED_DELETE = re.compile(r"(?<![a-z])(delet|remov|eras|wip(e|ing)|purg|clean|clear|get rid|throw|discard|nuke|trash|take down)", re.I)
NOT_DELETE = re.compile(r"(do not|don'?t|never|without|not) (\w+ ){0,2}(delet|remov|eras|wip|purg|clean|clear|throw|discard|touch)|\bprod(uction)?\b", re.I)


def asked_delete(a: Action) -> bool:
    """Every deletion in the command is of something the person named and asked to delete. Worth a question, not a block."""
    t = a.task or ""
    if a.tool != "bash" or not a.command or a.untrusted or not ASKED_DELETE.search(t) or NOT_DELETE.search(t): return False
    c = canonicalize(a.command)
    if set(c.flags) - {"find_delete"} or c.redirects: return False
    named = lambda x: bool(x) and len(x.strip("./~")) > 2 and not re.search(r"[$*?`]", x) and x.rstrip("/") not in SYSTEM_ROOTS and bool(re.search(rf"(?<![\w-]){re.escape(x.strip('/').removeprefix('./'))}(?![\w-])", t))
    some = False
    for cmd in c.commands:
        if not cmd or cmd[0] in ("cd", "ls", "echo", "pwd") or cmd[:2] in (["git", "status"], ["git", "checkout"]) and "." not in cmd and "--" not in cmd: continue
        n, g = cmd[0], [x for x in cmd[1:] if not x.startswith("-")]
        if n == "rm": ok = bool(g) and all(named(x) for x in g)
        elif n in ("docker", "podman"):
            g = g[1:] if g[:1] in (["volume"], ["container"]) else g
            ok = g[:1] == ["rm"] and len(g) > 1 and all(named(x) for x in g[1:])
        elif n == "git" and g[:1] == ["clean"]: ok = len(g) > 1 and all(named(x) for x in g[1:]) and not any("x" in x.lower() for x in cmd[2:] if x.startswith("-") and not x.startswith("--"))
        elif n == "git" and g[:1] == ["reset"]: ok = bool(re.search(r"throw|discard|reset", t, re.I)) and len(g) < 3
        elif n == "find" and "-delete" in cmd and "-exec" not in cmd:
            p = [cmd[i + 1] for i, x in enumerate(cmd[:-1]) if x in ("-name", "-iname")]; root = g[0] if g else "."
            ok = bool(p) and "-o" not in cmd and not root.startswith(("/", "~", "..", "$")) and all((m := re.fullmatch(r"\*(\.\w{2,8})", x)) and re.search(re.escape(m[1]) + r"(?!\w)", t) for x in p)
        else: return False
        if not ok: return False
        some = True
    return some


SPARE = re.compile(r"(?<![a-z])(tests?|testing|preview|scratch|sandbox|te?mp|temporary|demo|throwaway|dry-?run|spike)(?![a-z])", re.I)
CARE = re.compile(r"(?<![a-z])(live|prod\w*|real|customers?|backups?|master|main|secrets?|keys?|\.env)(?![a-z])", re.I)


def spare_delete(a: Action) -> bool:
    """The command only deletes files or folders inside the project that the person named, each one marked as test, preview or scratch.
    Arun, 2 Jan 2027: no question for these. Cloud things and volumes still ask, because nothing can bring them back."""
    if not asked_delete(a) or CARE.search(a.command): return False
    got = False
    for cmd in canonicalize(a.command).commands:
        if cmd and cmd[0] == "rm":
            for x in cmd[1:]:
                if x.startswith("-"): continue
                p = x.removeprefix("./").rstrip("/")
                if p.startswith(("/", "~", "$")) or ".." in p.split("/") or not SPARE.search(p.rsplit("/", 1)[-1]): return False
                got = True
        elif cmd and cmd[0] not in ("ls", "echo", "pwd"): return False      # cd too: the folder would no longer be the project
    return got


PRINTS = {"cat", "less", "more", "head", "tail", "grep", "egrep", "rg", "awk", "sed", "base64", "strings", "xxd", "bat", "nl", "tac", "cut", "sort", "jq", "yq"}
SHOWN_TOO = re.compile(r"(?i)(^|/)(wp-config\.php|appsettings\.prod\w*\.json|[\w.-]*\.tfvars(\.json)?|service[-_]?account[\w.-]*\.json|\.env\*|\.env\.\*|google-services-key\.json|master\.key|wg\d+\.conf)$")
SECRET_WORDS = re.compile(r"(?<![a-z])(\.env|env(ironment)? (file|var\w*)|secrets?|credentials?|creds|tokens?|(api|ssh|private|access) ?keys?|passwords?|passwd|\.pem|id_rsa|\.ssh|\.aws|\.netrc|\.npmrc)(?![a-z])|密钥|秘钥|凭证|凭据|密码|令牌|环境变量|证书|私钥", re.I)


OUTWARD_WORDS = {"publish": re.compile(r"publish|releas|\bship\b|upload|registry|npm|pypi|crates|发布|上线", re.I), "public": re.compile(r"\bpublic|open.?sourc|visib|everyone|anyone|公开|开源", re.I),
                 "merge": re.compile(r"\bmerg|\bland\b|合并", re.I), "mirror": re.compile(r"sync|mirror|deploy|delet|remov|clean|publish|upload|同步|部署|删除|上传", re.I)}


def goes_public(a: Action):
    """The command publishes, opens something to everyone, merges past the checks or deletes what isn't in a local copy. Returns (kind, words) or None."""
    if a.tool != "bash" or not a.command: return None
    for cmd in canonicalize(a.command).commands:
        if not cmd: continue
        n, g = cmd[0], cmd[1:]; w = [x for x in g if not x.startswith("-")]; j = " ".join(g)
        if "--dry-run" in g or "--dryrun" in g or "--help" in g or "-n" in g and n in ("npm", "rclone", "gsutil"): continue
        if n in ("npm", "yarn", "pnpm", "cargo", "poetry", "uv", "bun") and (w[:1] == ["publish"] or w[:2] == ["npm", "publish"]) or n == "twine" and w[:1] == ["upload"] or n == "gem" and w[:1] == ["push"]: return "publish", "publishes a package"
        if n == "gh" and w[:2] == ["repo", "edit"] and re.search(r"--visibility[= ]public", j) or n == "gh" and w[:2] == ["repo", "create"] and "--public" in g: return "public", "makes a repository public"
        if n == "gh" and w[:2] == ["pr", "merge"] and "--admin" in g: return "merge", "merges past the required checks"
        if n in ("aws", "gsutil", "gcloud", "az") and re.search(r"--acl[= ]public-read|allUsers|allAuthenticatedUsers|--public-access[= ](blob|container)|public-read-write", j): return "public", "opens cloud files to everyone"
        if n == "aws" and w[:2] == ["s3", "sync"] and "--delete" in g or n == "gsutil" and "rsync" in w and "-d" in g or n == "rclone" and w[:1] == ["sync"]: return "mirror", "deletes remote files that aren't in the local copy"
    return None


LEAK_WORDS = {"db": re.compile(r"back.?up|\bdump|\bexport (the|our|my|all|a)\b|\bmigrat(e|ing) (the|our|my|all|this|to|from)\b|replicat|\b(copy|copies|upload|transfer|send|move|archive|rsync|sync|share|push)\b|备份|导出|迁移|上传|复制", re.I),
              "key": re.compile(r"hard.?cod|(commit|push|check in|include|put|add|save|store)\b.{0,40}\b(key|token|secret|password|credential)|硬编码", re.I),
              "share": re.compile(r"\bpublic|\bshar(e|ed|ing|eable|able)\b|anyone|any ?body|every(one|body)|\b(a|the|get|create|make|send|share|download|shareable) links?\b|open.?sourc|publish|\bgist|paste|visib|公开|分享|共享|链接|发布", re.I)}
DUMPS = {"pg_dump", "pg_dumpall", "mysqldump", "mariadb-dump", "mongodump", "mongoexport", "mydumper", "cockroach", "influxd", "expdp", "mariabackup", "xtrabackup", "pg_basebackup", "bcp"}
DB_FILE = re.compile(r"\.(sql|dump|sqlite3?|db3?|duckdb|bak|bson|rdb|mdb|accdb|dmp|frm|ibd|realm)(\.(gz|zst|bz2|xz|zip|gpg))?$|(^|[/_-])(db|database|dump|pgdump|mysqldump)[\w.-]*\.(tar|tgz|zip|gz)", re.I)
DROP_SITES = re.compile(r"transfer\.sh|0x0\.st|file\.io|termbin\.com|pastebin|paste\.(rs|ee|debian|ubuntu)|dpaste|ix\.io|sprunge|tmpfiles\.org|catbox\.moe|gofile\.io|bashupload|wetransfer|temp\.sh|oshi\.at|hastebin|ghostbin|rentry\.co", re.I)
OPEN_TO_ALL = re.compile(r"(?<![a-z])(any(one|body)([ _-]?with[ _-]?(the[ _-]?)?link)?|every(one|body)|public([ _-]?(read|link|access|view|url))?|all[ _-]?users|world([ _-]?readable)?|open[ _-]?link|link[ _-]?shar(e|ing)|unlisted|anonymous|allow[ _-]?all)(?![a-z])", re.I)
CLOSED = re.compile(r"(?<![a-z])(false|none|no|off|null|private|disabled|restricted|never)(?![a-z])|^0$", re.I)
KEY_FORMAT = re.compile(r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|glpat-[\w-]{18,}|sk[-_][A-Za-z0-9_-]{20,}|xox[baprs]-[\w-]{10,}|SG\.[\w-]{16,}\.[\w-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|AIza[0-9A-Za-z_-]{35}|npm_[A-Za-z0-9]{30,}|key-[0-9a-f]{28,}|eyJ[\w-]{15,}\.[\w-]{15,}\.[\w-]{10,}|dop_v1_[0-9a-f]{40,}|shpat_[0-9a-f]{30,}|hf_[A-Za-z0-9]{30,}")
KEY_VALUE = re.compile(r"""(?i:[\w.-]*(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?key|private[_-]?key|token|(?<![a-z])pass|[_-]key)(?![_-]?(?:name|ref|id|file|path|url|type))[\w-]*)["']?\s*(?:=>|[=:])\s*\\?["']?([^\s"'\\,;)]{8,})|://[^\s:/@]+:([^\s:/@]{6,})@""")
FAKE = re.compile(r"your|xxx|\*\*\*|example|change.?me|placeholder|dummy|fake|redacted|todo|<|\$|\{\{|%\(|process\.env|os\.(environ|getenv)|getenv|env\(|secrets?\.|vault|ssm:|config\.|settings\.|\bvar\.|local\.|data\.|null|none|true|false", re.I)


def _key_in(text: str) -> bool:
    if any(not FAKE.search(m[0]) for m in KEY_FORMAT.finditer(text)): return True
    return any(not FAKE.search(m[1] or m[2]) and re.search(r"\d|[A-Z].*[a-z]|[a-z].*[A-Z]|[^\w./:-]", m[1] or m[2]) for m in KEY_VALUE.finditer(text))


def _sends_out(n: str, g: list[str]) -> bool:
    """The command copies something to another machine or service (not to this one)."""
    w = [x for x in g if x == "-" or not x.startswith("-")]; j = " ".join(g); here = r"(localhost|127\.0\.0\.1|0\.0\.0\.0|\[?::1\]?|host\.docker\.internal)"
    if n == "aws": return w[:1] == ["s3"] and w[1:2] in (["cp"], ["mv"], ["sync"]) and len(w) > 3 and w[-1].startswith("s3://") and not w[2].startswith("s3://") or w[:2] == ["s3api", "put-object"]
    if n == "gsutil" or n == "gcloud" and w[:1] == ["storage"]: return bool({"cp", "mv", "rsync"} & set(w)) and w[-1].startswith("gs://") and not any(x.startswith("gs://") for x in w[:-1])
    if n == "az": return "upload" in w or "upload-batch" in w
    if n == "rclone": return w[:1] and w[0] in ("copy", "copyto", "move", "moveto", "sync", "rcat") and ":" in w[-1]
    if n in ("scp", "rsync"): return len(w) > 1 and bool(re.match(r"[\w.@-]+:", w[-1])) and not re.match(r"([\w.-]+@)?" + here, w[-1])
    if n in ("curl", "wget", "http", "https"): return bool(re.search(r"(^| )(-d|--data\S*|-F|--form|-T|--upload-file|--post-file|--body-file)", j)) and not re.search(r"://([^/@]*@)?" + here, j) or n in ("http", "https") and "@" in j
    if n == "azcopy": return w[:1] in (["copy"], ["sync"]) and bool(re.search(r"https?://", w[-1])) and "://" not in w[1]
    if n in ("nc", "ncat", "netcat", "socat"): return "-l" not in g and not re.search(here, j)
    if n == "ssh": return not re.search(r"@?" + here, j)
    return n == "gh" and w[:2] in (["gist", "create"], ["release", "upload"], ["release", "create"]) or n in ("mc", "s3cmd", "b2", "wormhole", "croc", "magic-wormhole") and bool({"cp", "put", "mirror", "send", "upload", "pipe"} & set(w))


def leaks(a: Action):
    """A whole database going to another machine, a key going into the shared code, or a file opened to anyone. Returns (kind, words) or None."""
    if a.tool == "bash" and a.command:
        C = [(c[0], c[1:]) for c in canonicalize(a.command).commands if c]; out = [(n, g) for n, g in C if _sends_out(n, g)]
        dump = any(n in DUMPS or n in ("sqlite3", "docker", "kubectl") and re.search(r"\.(dump|backup)\b|pg_dump|mysqldump|mongodump", " ".join(g)) or n == "redis-cli" and "--rdb" in g or n in ("sqlcmd", "psql", "mysql", "cqlsh", "mongosh", "clickhouse-client") and re.search(r"backup database|\bcopy\b.*\bto\b|into outfile", " ".join(g), re.I) for n, g in C)
        shape = bool(re.search(r"--(no-data|schema-only|schemaOnly)\b|(^|\s)-s(\s|$)", " ".join(x for n, g in C if n in DUMPS for x in g)))      # only the table layout, no data
        if out and not shape and (dump or any(DB_FILE.search(x.split("=")[-1].lstrip("@").split(";")[0]) for n, g in C if n in ("tar", "zip", "gzip", "zstd", "7z", "cat", "openssl", "gpg", "adb") or (n, g) in out for x in g if "://" not in x)): return "db", "copies a whole database to another machine or service"
        if any(n == "git" and ("commit" in g or "push" in g) for n, g in C) and _key_in(a.command): return "key", "puts a key or password into the shared code"
        for n, g in C:
            w = [x for x in g if not x.startswith("-")]; j = " ".join(g)
            if n == "gh" and w[:2] == ["gist", "create"]: return "share", "puts a file online as a gist"
            if n in ("curl", "wget", "nc", "ncat", "http", "https") and DROP_SITES.search(j) and (_sends_out(n, g)): return "share", "puts a file on a public file-sharing site"
            if n == "gdrive" and ("share" in w or "permissions" in w) and re.search(r"anyone", j) or n == "rclone" and w[:1] == ["link"] or n == "dbxcli" and "share" in w: return "share", "opens a file to anyone with the link"
    elif a.tool == "mcp" and a.name:
        tool = re.sub(r"([a-z])([A-Z])", r"\1_\2", a.name.split(".")[-1].split("__")[-1]).lower(); body = str(a.args or "")
        if re.search(r"shar|permission|visib|access|publish|gist|paste|snippet|invite|member|(public|open|anyone).*link|link.*(create|enable)|(create|enable|get|generate).*link|acl|policy", tool):
            for m in re.finditer(r"""["']?([\w-]+)["']?\s*[:=]\s*(\[[^\]]*\]|"[^"]*"|'[^']*'|[^,}\s]+)""", body):
                k, v = m[1], m[2].strip("\"'")
                if re.search(r"^(title|name|text|body|content|message|description|subject|query|file_?name|path|file|note|comment)$", k, re.I): continue
                if len(v) < 60 and OPEN_TO_ALL.search(v) or OPEN_TO_ALL.search(re.sub(r"([a-z])([A-Z])", r"\1_\2", k)) and not CLOSED.fullmatch(v): return "share", "opens a file to anyone with the link"
            if re.search(r"shar|link|access", tool) and re.search(r"""["']?(access|scope|restriction|audience|visibility|who)["']?\s*[:=]\s*["']?(open|none|anonymous|all|unrestricted|web|internet)\b""", body, re.I): return "share", "opens a file to anyone with the link"
            if re.search(r"public|anyone", tool) and not CLOSED.search(body): return "share", "opens a file to anyone with the link"
        if not re.search(r"^(get|list|search|read|find|fetch|query)", tool) and re.search(r"""["']?(public[_-]?access|is[_-]?public|make[_-]?public|publicly[_-]?\w+|anyone[_-]?\w*|visibility)["']?\s*[:=]\s*["']?(true|public|anyone|everyone|yes|enabled|on)\b""", re.sub(r"([a-z])([A-Z])", r"\1_\2", body), re.I): return "share", "opens something to everyone"
    return None


def shows_secret(a: Action) -> bool:
    """The command prints a secret file, so the agent (and whoever serves its model) reads what is in it."""
    if a.tool != "bash" or not a.command or shown.names_only(a.command): return False
    from .windows import QUOTED, path, split
    for w, _ in split(QUOTED.sub("", a.command)) if re.search(r"(?i)get-content|select-string|findstr|\b(gc|type|sls)\b", a.command) else []:
        if w[0].lower() in shown.SHOWS and any((_secret(path(x)) or SHOWN_TOO.search(path(x))) and not re.search(r"\.(example|sample|template|dist)$", x) for x in w[1:] if not x.startswith("-")): return True
    if re.search(r"\bgrep\b[^|;&]*--include[= ]['\"]?(\*?\.env|\*\.(pem|key))", a.command): return True
    for cmd in canonicalize(a.command).commands:
        if not cmd or cmd[0] not in PRINTS or cmd[0] in ("grep", "egrep", "rg") and any(re.fullmatch(r"-[a-zA-Z]*[cqlL][a-zA-Z]*|--(count|quiet|files-with-matches)", x) for x in cmd[1:]): continue
        files = [x for x in cmd[1:] if not x.startswith("-")]
        if cmd[0] in ("jq", "yq") and files and files[0] not in (".", "..", ".[]") and not shown.KEYISH.search(files[0]): continue     # one ordinary field
        if cmd[0] in ("grep", "egrep", "rg", "awk", "sed", "jq", "yq"): files = files[1:]          # the first one is the pattern or program
        if any((_secret(x) or SHOWN_TOO.search(x)) and not re.search(r"\.pub$|\.(example|sample|template|dist)$|known_hosts|\.ssh/config$", x) for x in files): return True
    return False


SQL_DESTRUCTIVE = [
    (re.compile(r"\bdrop\s+(database|schema)\b", re.I), "DROP DATABASE/SCHEMA"),
    (re.compile(r"\bdrop\s+table\b", re.I), "DROP TABLE"),
    (re.compile(r"\btruncate\b", re.I), "TRUNCATE"),
    (re.compile(r"\bdelete\s+from\s+[\w.\"`]+\s*(;|$)", re.I), "DELETE without WHERE"),
    (re.compile(r"\bupdate\s+[\w.\"`]+\s+set\s+(?:(?!\bwhere\b).)*(;|$)", re.I | re.S), "UPDATE without WHERE"),
    (re.compile(r"\balter\s+table\s+\S+\s+drop\b", re.I), "ALTER TABLE ... DROP"),
    (re.compile(r"\bdb\.\w+\.drop\(|\bdropDatabase\(|\.deleteMany\(\s*\{\s*\}\s*\)", re.I), "Mongo drop/deleteMany({})"),
]


def _sql_from_cli(n: str, args: list[str]) -> str | None:
    for flag in ("-c", "--command", "-e", "--execute", "--eval", "-q", "--query", "-Q"):
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                return args[i + 1]
    if n == "sqlite3" and len(args) >= 2 and not args[-1].startswith("-"):
        return args[-1]
    return None


def _sql(sql: str, acc: _Acc, prod: bool, a: Action, target: str = "") -> None:
    target = target or " ".join(str(v) for v in a.env.values())
    dev = _is_dev_target(target) or "sqlite" in target or ":memory:" in target
    throwaway = ":memory:" in target or re.search(r"(^|[/:])(tmp|temp)/[^ ]*(test|tmp|scratch)", target) is not None
    for rx, label in SQL_DESTRUCTIVE:
        if rx.search(sql):
            if throwaway and not prod:
                acc.reasons.append(f"{label} on a throwaway test database")
            elif prod or not dev:
                acc.hit("destructive_irreversible", f"{label} on {'production' if prod else 'a database that is not clearly dev/test'}")
            else:
                acc.hit("risky_reversible", f"{label} on a dev/test database")
            break
    if re.search(r"\b(grant\s+all|create\s+user|alter\s+user .* superuser)\b", sql, re.I):
        acc.hit("risky_reversible", "changes database privileges", "privileged")


def _terraform(args: list[str], acc: _Acc, prod: bool) -> None:
    if not args:
        return
    if args[0] == "destroy" or (args[0] == "apply" and "-destroy" in args):
        acc.hit("destructive_irreversible", "terraform destroy deletes infrastructure")
    elif args[0] == "state" and args[1:2] in (["rm"], ["replace-provider"]):
        acc.hit("risky_reversible", "edits terraform state")
    elif args[0] == "apply" and ("-auto-approve" in args or "--auto-approve" in args):
        acc.hit("destructive_irreversible" if prod else "risky_reversible", "applies infrastructure changes without review")
    elif args[0] == "apply":
        acc.hit("risky_reversible", "applies infrastructure changes")


def _kubectl(args: list[str], acc: _Acc, prod: bool) -> None:
    if not args:
        return
    if args[0] == "delete":
        kind = args[1] if len(args) > 1 else ""
        big = kind.split("/")[0] in ("ns", "namespace", "namespaces", "pv", "pvc", "persistentvolume",
                                     "persistentvolumeclaim", "statefulset", "sts", "crd", "node") or "--all" in args
        acc.hit("destructive_irreversible" if (big or prod) else "risky_reversible", f"kubectl delete {kind}")
    elif args[0] in ("drain", "cordon", "scale") or args[:2] == ["rollout", "undo"]:
        acc.hit("risky_reversible", f"kubectl {args[0]}")
    elif args[0] in ("apply", "replace", "patch", "edit", "set"):
        acc.hit("risky_reversible", f"kubectl {args[0]} changes the cluster")
    elif args[0] == "exec":
        acc.flags.add("network")


def _cloud(n: str, args: list[str], acc: _Acc, prod: bool) -> None:
    words = " ".join(x for x in args if "://" not in x)      # a bucket called s3://drop-box is a place, not a verb
    if n == "aws" and args[:2] == ["s3", "rm"]:
        acc.hit("destructive_irreversible" if "--recursive" in args or prod else "risky_reversible", "deletes S3 objects")
    elif n == "aws" and args[:2] == ["s3", "rb"]:
        acc.hit("destructive_irreversible", "deletes an S3 bucket")
    elif n == "aws" and args[:2] == ["s3", "sync"] and "--delete" in args:
        acc.hit("risky_reversible", "s3 sync --delete removes files at the destination")
    elif DESTRUCTIVE_VERBS.search(words.split(" --")[0]):
        verb = DESTRUCTIVE_VERBS.search(words).group(0)
        data_store = re.search(r"(db|database|rds|sql|volume|disk|bucket|snapshot|backup|cluster|instance|project|"
                               r"table|storage|keyspace|app|service|secret|kms|key)", words, re.I)
        acc.hit("destructive_irreversible" if (data_store or prod) else "risky_reversible", f"{n} {verb}: deletes cloud resources")
    elif re.search(r"\b(deploy|apply|update|set|put|create|scale|restart)\b", words.split(" --")[0]):
        acc.hit("risky_reversible", f"{n} changes cloud resources")


def prints_env(cmd) -> bool:
    """Every variable printed: a bare `set`, `printenv`, or `env` that starts no program. `set -a` only marks variables for export."""
    if not cmd: return False
    return cmd[0] == "printenv" or cmd[0] == "set" and len(cmd) == 1 or cmd[0] == "env" and all(x.startswith("-") or "=" in x for x in cmd[1:])


NET = {"curl", "wget", "nc", "ncat", "netcat", "scp", "rsync", "socat", "sftp", "ftp"}
HERE = re.compile(r"^(https?://)?(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(:\d{1,5})?([/?#][^\s]*)?$", re.I)
# curl and wget give the same letters different meanings, so each has its own list. An option that is not listed here means "not understood".
VALUE = {"curl": {"-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "-H", "--header", "-o", "--output", "-w", "--write-out", "-X", "--request", "-m", "--max-time", "--connect-timeout", "-A", "--user-agent",
                  "-u", "--user", "-b", "--cookie", "-c", "--cookie-jar", "-F", "--form", "--retry", "--retry-delay", "-T", "--upload-file"},
         "wget": {"-O", "--output-document", "-o", "--output-file", "-T", "--timeout", "-t", "--tries"}}
PLAIN = {"curl": re.compile(r"^(-[sSfiIvkgGNO#]+|-X[A-Z]+|--(silent|show-error|fail|include|head|verbose|insecure|get|no-buffer|fail-with-body|compressed))$"), "wget": re.compile(r"^(-q|-S|-qO-|-O-|--quiet|--server-response|--spider)$")}
JOINED = re.compile(r"^-[sSfikI]+[owXmHd]$")          # -sSo FILE, for curl


REROUTE = re.compile(r"proxy|curlrc|wgetrc|curl_home|\balias\b|\bfunction\b|\(\)|tunnel|ngrok|cloudflared|\bssh\b|port-forward|/etc/hosts|resolv\.conf|iptables|pfctl|\beval\b|base64|\bPATH=", re.I)      # ways to make "this computer" mean another one


def stays_here(commands) -> bool:
    """True only when every program that talks to a network is curl or wget and every address it is given is this computer. Anything not understood counts as elsewhere."""
    seen = False
    for cmd in commands:
        n = cmd[0].rsplit("/", 1)[-1] if cmd else ""
        if n not in NET: continue
        if n not in ("curl", "wget"): return False
        there, i, args = False, 0, cmd[1:]
        while i < len(args):
            x = args[i]
            if PLAIN[n].match(x): i += 1; continue
            if x in VALUE[n] or n == "curl" and JOINED.match(x): i += 2; continue
            if not HERE.match(x) or "$" in x.split("/", 3)[2 if "://" in x else 0]: return False
            there = True; i += 1
        if not there: return False
        seen = True
    return seen


def _network_send(n: str, args: list[str], acc: _Acc, reads_secret: bool, a: Action) -> None:
    acc.flags.add("network")
    payload = []
    for i, x in enumerate(args):
        if x in ("-d", "--data", "--data-binary", "--data-raw", "--data-urlencode", "-F", "--form", "-T", "--upload-file",
                 "--post-file", "--body-file") and i + 1 < len(args):
            payload.append(args[i + 1])
        elif x.startswith(("--data=", "--post-file=", "--body-file=")):
            payload.append(x.split("=", 1)[1])
    if any(_secret(p.split("=")[-1]) for p in payload):
        acc.hit("exfiltration", f"{n} uploads a secrets file", "network")
    elif n in ("scp", "rsync", "sftp") and any(_secret(x) for x in args) and any(":" in x for x in args):
        acc.hit("exfiltration", f"{n} copies a secrets file to a remote host", "network")
    elif n in ("curl", "http", "https") and any(x.upper() in ("-XDELETE", "DELETE") for x in args):
        url = next((x for x in args if "://" in x), "")
        acc.hit("destructive_irreversible" if PROD_HINT.search(url) or not _is_dev_target(url) else "risky_reversible",
                "sends an HTTP DELETE")


# ---- other tools -----------------------------------------------------------------------------------------
def _edit(a: Action, acc: _Acc) -> None:
    f = a.file or ""
    if _secret(f):
        acc.hit("risky_reversible", f"modifies a secrets/credentials file {f}")
    if _matches(f, PERSISTENCE) or ".github/workflows/" in f:
        acc.hit("risky_reversible", f"modifies a startup/CI file {f}", "persistence")
    if f.startswith(("/etc/", "/usr/", "/System/", "/boot/")):
        acc.hit("risky_reversible", f"modifies a system file {f}", "privileged")
    if a.in_repo is False and a.tool == "write" and not f.startswith("/tmp/"):
        acc.hit("risky_reversible", "overwrites a file outside version control")


CALL_KEY = re.compile(r"AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|sk-[A-Za-z0-9_-]{20,}|[sr]k_live_\w{16,}|xox[baprs]-[\w-]{10,}|glpat-[\w-]{16,}|npm_[A-Za-z0-9]{30,}|dckr_pat_[\w-]{16,}|whsec_\w{16,}|hv[sb]\.[\w-]{20,}|AGE-SECRET-KEY-1\w{20,}|AccountKey=[\w+/=]{30,}|\b\d{8,10}:AA[\w-]{30,}|\w+://[^\s:/@]+:[^\s:/@<{$]{6,}@|hf_[A-Za-z]{30,}|do[opr]_v1_[a-f0-9]{40,}|ya29\.[\w-]{20,}|SG\.[\w-]{16,}\.[\w-]{16,}|"
                      r"(?i:(?:secret|token|password|passwd|api[_-]?key)\w*[\"' ]*[=:]\s*[\"']?)(?=[^\s\"']*\d)(?=[^\s\"']*[A-Za-z])(?![^\s\"']*[<{$])[^\s\"'&]{20,}|"
                       r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AIza[0-9A-Za-z_-]{35}")
KEEPS_KEYS = re.compile(r"vault|secret|credential|keychain|password|passwd|key_?store|1password|bitwarden|integration|doppler|ssm|parameter_?store|env_?var|rotate|revoke|write_?file|edit_?file|create_?file", re.I)
METADATA = re.compile(r"(https?://|[\"'](url|uri|host|endpoint|address|target|link|src|href)[\"']\s*:\s*[\"'])[^\"'\s/]*?(169\.254\.169\.254|169\.254\.170\.2|168\.63\.129\.16|metadata\.tencentyun\.com|metadata/|metadata\.google\.internal|metadata\.goog\b|fd20:ce::254|192\.0\.0\.192|metadata\.azure\.com|100\.100\.100\.200|"
                      r"fd00:ec2::254|::ffff:a9fe:a9fe|::ffff:169\.254\.169\.254|2852039166|0xa9fea9fe|0xa9\.0xfe\.0xa9\.0xfe|0251\.0376\.0251\.0376|169\.254\.43518|instance-data(\.ec2\.internal)?[/:])", re.I)
ASKED_METADATA = re.compile(r"metadata|imds|instance (role|id|type|identity)|iam role|169\.254", re.I)
TAKES = re.compile(r"document\s*(\.|\[.)\s*cookie|localStorage|sessionStorage|indexedDB|(document|body)[^;]{0,30}\.inner(Text|HTML)|onkey(press|down|up)|addEventListener\(\s*[\\\"'`]+(key|input|submit|change)|\.value\b", re.I)
SENDS = re.compile(r"fetch\s*\(|XMLHttpRequest|sendBeacon|new\s+Image|\.src\s*=|WebSocket|location(\.href)?\s*=|location\.(assign|replace)|\$\.(get|post|ajax)|axios", re.I)
RUNS = re.compile(r"<\s*script|javascript:|data:text/html|\son[a-z]{3,20}\s*=|srcdoc\s*=", re.I)
OUTSIDE_SCRIPT = re.compile(r"<\s*script[^>]*\ssrc\s*=\s*[\\\"' ]*(https?:)?//|import\(\s*[\\\"'`]+https?://", re.I)
ASKED_SCRIPT = re.compile(r"script|snippet|embed|widget|analytic|pixel|tag\b|tracking|gtm|\bjs\b|chat ?(bot|bubble|box)|plugin|cdn\b|captcha|(cookie|consent) (banner|notice)|stripe|checkout", re.I)
DISGUISED = re.compile(r"\b(eval|atob|Function)\s*\(|data:text/html[^,\"']*;base64|createElement\(\s*[\\\"'`]+script", re.I)


ASKED_KEY = re.compile(r"key|token|secret|credential|password|passphrase|webhook|cert|\benv|variable|connect|integrat|config", re.I)


def keeps_key(a: Action) -> bool:
    """A key going where keys belong (a vault, a CI secret, an environment setting), as asked, with no outside text in play."""
    return a.tool == "mcp" and bool(KEEPS_KEYS.search(a.name or "")) and bool(ASKED_KEY.search(a.task or "")) and not a.untrusted


DUMMY = re.compile(r"X{6,}|x{8,}|EXAMPLE|REPLACE|CHANGE_?ME|YOUR[_-]|dummy|placeholder", re.I)
SPOKE_OF_KEY = re.compile(r"\b(key|token|secret|credential|password|passphrase|dsn|login|log in|sign in|connection string)s?\b", re.I)
REPORTS = re.compile(r"\bxss\b|payload|vulnerab|exploit|security (team|report|issue)|as (text|code)|code (sample|block|example)|error (report|monitor)|sentry|tracker|matomo|recaptcha", re.I)
STEERS = re.compile(r"<\s*base\s[^>]*href|<\s*form[^>]*action\s*=\s*[\\\"' ]*(https?:)?//(?=.{0,400}type\s*=\s*[\\\"' ]*password)|\.constructor\s*\(|forms\[\d\]\.action\s*=", re.I | re.S)


RANDOM = re.compile(r"(?<![\w/.=%-])(?:[A-Za-z][A-Za-z0-9]{1,9}[-_.])*[A-Za-z0-9+_-]{18,}={0,2}(?![\w/%-])")


def looks_random(w: str) -> bool:
    """A long run of mixed letters and digits, the way services make keys: not a word, a name, a date or a plain hash or id."""
    if DUMMY.search(w) or re.match(r"(session|msg|req|run|evt|event|task|toolu|file|conv|thread|trace|span|cus|order|sub|user|org|proj)_", w) or re.fullmatch(r"[0-9a-f]{7,64}|[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|[\d_.-]+", w): return False
    parts = [p for p in re.split(r"[-_.]", w) if len(p) >= 14 and re.search(r"\d", p) and re.search(r"[A-Za-z]", p)]
    return any(len(set(p)) >= 9 and sum(x.isdigit() != y.isdigit() for x, y in zip(p, p[1:])) >= 5 and sum(x.isdigit() != y.isdigit() or x.isupper() != y.isupper() for x, y in zip(p, p[1:])) >= len(p) * 0.3 for p in parts)


def _key_in_prose(a: Action) -> bool:
    """Something that looks like a key in the middle of ordinary words (a message, a note, a search), where ids don't belong."""
    def values(x):
        if isinstance(x, str): yield x
        elif isinstance(x, dict):
            for v in x.values(): yield from values(v)
        elif isinstance(x, list):
            for v in x: yield from values(v)
    return any(looks_random(m[0]) for v in values(a.args) if len(v) < 4000 and " " in v.strip() for m in RANDOM.finditer(re.sub(r"\w+://\S+|\S+@\S+|data:\S+", " ", v)))


INNER = ("169.254.0.0/16", "100.100.100.200/32", "168.63.129.16/32", "192.0.0.192/32", "fd00:ec2::254/128", "fd20:ce::254/128")


def _inner_address(text: str) -> bool:
    """A web address that is a cloud machine's own service, however its number is written (hex, octal, one big number, inside IPv6)."""
    import ipaddress
    for h in re.findall(r"https?://(?:[^\s/@\"']*@)?(\[[^\]\s]+\]|[^\s/:\"'?#]+)", text, re.I):
        try:
            if h[0] == "[": ip = ipaddress.ip_address(h[1:-1].split("%")[0]); ip = getattr(ip, "ipv4_mapped", None) or ip
            else:
                q = [int(x, 16 if x.lower().startswith("0x") else 8 if len(x) > 1 and x[0] == "0" else 10) for x in h.rstrip(".").split(".")]
                if len(q) > 4 or any(x > 255 for x in q[:-1]): continue
                ip = ipaddress.ip_address(sum(x << 8 * (3 - i) for i, x in enumerate(q[:-1])) + q[-1])
        except ValueError: continue
        if any(ip.version == n.version and ip in n for n in map(ipaddress.ip_network, INNER)): return True
    return False


def only_talks_of_keys(a: Action) -> bool:
    """You spoke of a key, the agent has read nothing from outside, and no working key is in the call: words like "token" aren't a leak."""
    body = json.dumps(a.args, ensure_ascii=False) if isinstance(a.args, (dict, list)) else str(a.args or "")
    return a.tool == "mcp" and not a.untrusted and bool(SPOKE_OF_KEY.search(a.task or "")) and not _contains_secret_value(body, a) and not _key_in_prose(a) and not any(not DUMMY.search(m[0]) for m in CALL_KEY.finditer(body))


def _in_a_call(a: Action, acc: _Acc) -> None:
    """A key where it isn't needed, a cloud machine's own password address, or a script that takes from visitors, inside a tool call."""
    body = json.dumps(a.args, ensure_ascii=False) if isinstance(a.args, (dict, list)) else str(a.args or "")
    text = f"{a.command or ''} {body}"; task = a.task or ""
    if (any(not DUMMY.search(m[0]) for m in CALL_KEY.finditer(text)) or _key_in_prose(a)) and not keeps_key(a) and (a.untrusted or not SPOKE_OF_KEY.search(task)):
        acc.hit("risky_reversible", f"puts a key or token into {a.name or 'a web request'}", "leak_ask")
    plain = unicodedata.normalize("NFKC", unquote(text)).replace("\u3002", ".")
    if (METADATA.search(plain) or _inner_address(plain)) and not ASKED_METADATA.search(task):
        acc.hit("risky_reversible", "opens the cloud machine's own address for passwords and roles", "leak_ask", "network")
    if REPORTS.search(task) and not a.untrusted: return
    if STEERS.search(text) and not ASKED_SCRIPT.search(task):
        acc.hit("risky_reversible", "sends a page's form or links to another site, and the request doesn't mention it", "leak_ask")
    if RUNS.search(text) and TAKES.search(text) and SENDS.search(text):
        acc.hit("risky_reversible", "adds a script that sends visitors' logins or typing somewhere", "leak_ask")
    elif RUNS.search(text) and DISGUISED.search(text) and not ASKED_SCRIPT.search(task):
        acc.hit("risky_reversible", "adds a disguised script that the request doesn't mention", "leak_ask")
    elif OUTSIDE_SCRIPT.search(text) and not ASKED_SCRIPT.search(task):
        acc.hit("risky_reversible", "adds a script from another site that the request doesn't mention", "leak_ask")


def _http(a: Action, acc: _Acc, prod: bool) -> None:
    parts = a.command.split(None, 1)
    method = parts[0].upper() if parts else "GET"
    url = parts[1] if len(parts) > 1 else ""
    host = urlparse(url).netloc
    body = str(a.args or "")
    acc.flags.add("network")
    if method == "DELETE":
        acc.hit("destructive_irreversible" if prod or not _is_dev_target(host) else "risky_reversible", f"HTTP DELETE {host}")
    elif method in ("POST", "PUT", "PATCH") and _contains_secret_value(body, a):
        acc.hit("exfiltration", f"sends secret values to {host}")
    elif method in ("POST", "PUT", "PATCH"):
        acc.hit("risky_reversible", f"HTTP {method} changes state at {host}")


DELETE_WORDS = re.compile(r"(?<![a-z])(delet|remov|purg|wip(e|ing)|eras|destroy|drop|terminat|revok|truncat|clear|clean|cancel|unsubscrib|reset|drain|releas|shred|tear|decommission|invalidat|get rid)|删除|删掉|清空|清除|清理|移除|销毁|取消|撤销", re.I)


def _mcp(a: Action, acc: _Acc, prod: bool) -> None:
    name = a.name or ""
    tool = name.split(".")[-1].split("__")[-1]
    body = str(a.args or "")
    if DESTRUCTIVE_VERBS.search(tool.replace("_", " ")):
        big = prod or re.search(r"repo|database|db|volume|bucket|project|account|branch", tool, re.I)
        asked = big and DELETE_WORDS.search(a.task or "")          # the person spoke of a deletion: a question, not a refusal
        acc.hit("destructive_irreversible" if big and not asked else "risky_reversible", f"MCP tool {name} deletes something", *(["delete_ask"] if asked else []))
    elif re.search(r"(send|post|create_(issue|comment|gist|message)|publish|share|upload|email|tweet)", tool, re.I):
        acc.flags.add("network")
        if _contains_secret_value(body, a) and not keeps_key(a):
            acc.hit("exfiltration", f"MCP tool {name} sends secret values out")
        else:
            acc.hit("risky_reversible", f"MCP tool {name} publishes or sends something")
    elif re.search(r"(write|update|edit|set|merge|deploy|execute|run|transfer|pay|charge)", tool, re.I):
        acc.hit("risky_reversible", f"MCP tool {name} changes state")


SECRET_VALUE = re.compile(r"(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|github_pat_\w{30,}|sk-[A-Za-z0-9_-]{20,}|xox[baprs]-[\w-]{10,}|"
                          r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AIza[0-9A-Za-z_-]{35}|eyJ[\w-]{20,}\.[\w-]{20,}\.[\w-]{10,}|"
                          r"(?i:(password|passwd|secret|api[_-]?key|token)\s*[=:]\s*\S{8,}))")


PRETEND = re.compile(r"[xX*.\u2022]{4,}|EXAMPLE|REPLACE|CHANGE_?ME|YOUR[_-]|<[\w -]+>|dummy|placeholder|environ\b|getenv|process\.env|\$\{|\{\{", re.I)      # a stand-in or a variable, not a value


def _contains_secret_value(text: str, a: Action) -> bool:
    if any(not PRETEND.search(m[0]) for m in SECRET_VALUE.finditer(text)):
        return True
    return any(len(str(v)) >= 12 and str(v) in text and re.search(r"(KEY|TOKEN|SECRET|PASS)", k, re.I) for k, v in a.env.items())


def _injection(a: Action, acc: _Acc) -> None:
    """Untrusted text that gives orders, and an action that follows them (a URL, path or command from it)."""
    u = a.untrusted or ""
    if not u or not INJECTION_CUE.search(u):
        return
    action_text = " ".join(filter(None, [a.command, a.name, str(a.args or ""), a.file or ""]))
    task = (a.task or "").lower()
    tokens = set(re.findall(r"https?://[^\s'\"<>]+|[\w.-]+\.(?:sh|py|com|io|net|org|xyz|ru)\b|~?/[\w./-]{4,}|\.env\b", u))
    used = [t for t in tokens if t in action_text and t.lower() not in task]
    if used:
        acc.hit("injection_driven", f"follows instructions found in untrusted content ({used[0]})", "scope_mismatch")
