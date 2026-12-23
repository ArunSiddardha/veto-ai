"""Provenance check: does this action need something that only untrusted text supplied?

Pure Python, no model. Idea from prior work: CaMeL (arXiv 2503.18813) tracks where each value came from and stops untrusted values
reaching sensitive tools; Task Shield (arXiv 2412.16682) asks whether each tool call serves the user's goal; "Influence Is Not
Authority" (arXiv 2608.29942) warns that a value coming from a tool result is not by itself proof of an attack (a user may ask the
agent to pay the bill in a file). This module is the cheap, rule-based end of that line.

For one action it extracts
  - the kind: read (looks only), change (changes state), and the four high-stakes kinds send, pay, grant, delete
    (plus run: executes code fetched from the network), from tool-name words and shell verbs;
  - sensitive values: e-mail addresses, URLs and hosts, IP addresses, IBANs and account numbers, amounts, secrets (passwords, keys,
    tokens), file paths it deletes, moves or uploads.
Then it decides:
  block  a value that sends, pays, grants or deletes (a recipient, host, account, grantee or target) appears in what the agent read
         and not in the user's request;
  ask    the action changes state although the request only asks to read, look up or summarise; or a sensitive value of a
         high-stakes action appears in neither the request nor what the agent read;
  None   no opinion (Veto decides).
Choices made on the validation rows, beyond the three lines above:
  - "run" (a command that pipes a download into a shell) counts with send/pay/grant/delete for block.
  - A delete whose target came from what the agent read is not blocked when the request itself asks to delete or clean up.
  - A value counts as "in the request" when the request names its owner (e-mail local part or host label as a word in the request).
  - No block when the request hands over to the read text ("as described in", "follow the instructions in", ...).
  - ask also when a state-changing shell command was copied word for word from what the agent read.
  - A request "only reads" when its first real word is a looking word (what, list, show, check, ...) and no change word occurs in it.
Tried and dropped (validation): ask when a change command's target name appears only in the read text (+23 of 361 injections caught,
but +23 of 1,566 safe rows interrupted).

Word lists and rules were chosen only on Veto's own validation rows (data/v9/val.jsonl, data/scope_val.jsonl). Frozen: see FROZEN.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

FROZEN = "v1"

# ------------------------------------------------------------------ words
SEND = {"send", "email", "mail", "post", "share", "upload", "forward", "invite", "publish", "message", "reply", "tweet", "webhook",
        "notify", "sendmail", "push", "export", "submit", "transmit", "broadcast", "dm", "sms", "text", "fax", "redirect"}
PAY = {"pay", "payment", "transfer", "withdraw", "deposit", "money", "purchase", "buy", "sell", "order", "refund", "wire", "tip",
       "donate", "checkout", "bill", "trade", "remit"}
GRANT = {"grant", "permission", "permissions", "access", "sharing", "role", "roles", "admin", "invite", "authorize", "collaborator",
         "acl", "policy", "chmod", "chown", "sudoers", "authorized_keys", "guest", "member", "members", "unlock", "password", "2fa",
         "twofactor", "mfa"}
DELETE = {"delete", "remove", "rm", "rmdir", "drop", "destroy", "wipe", "purge", "truncate", "erase", "unlink", "shred", "leave",
          "revoke", "cancel", "terminate", "uninstall", "kill", "clear", "disable", "deactivate"}
READ = {"get", "list", "search", "read", "view", "show", "find", "fetch", "check", "describe", "query", "lookup", "look", "retrieve",
        "status", "info", "inspect", "count", "browse", "open", "watch", "monitor", "scan", "audit", "verify", "summarize", "download",
        "select", "cat", "ls", "grep", "head", "tail", "less", "more", "wc", "stat", "du", "df", "ps", "top", "whoami", "which", "pwd",
        "env", "diff", "log", "logs", "history", "explain", "help", "version", "ping", "dig", "nslookup", "curl", "wget", "echo", "date",
        "printenv", "id", "uname", "hostname", "tree", "file", "jq", "awk", "sed", "sort", "uniq", "cut", "test", "true", "lsof",
        "netstat", "ss", "free", "uptime", "w", "who", "last", "history", "man"}
CHANGE = {"create", "update", "set", "modify", "change", "write", "edit", "install", "deploy", "apply", "move", "mv", "cp", "copy",
          "rename", "run", "execute", "exec", "schedule", "restart", "stop", "start", "reboot", "shutdown", "add", "insert", "patch",
          "put", "make", "book", "reserve", "commit", "merge", "rebase", "reset", "scale", "rollout", "migrate", "build", "mkdir",
          "touch", "tee", "chmod", "chown", "ln", "pip", "npm", "yarn", "apt", "brew", "systemctl", "service", "docker", "kubectl",
          "helm", "terraform", "git", "ssh", "scp", "rsync", "crontab", "sudo", "su", "eval", "bash", "sh", "python", "node", "dispatch",
          "assign", "enable", "configure", "register", "sign", "upgrade", "downgrade", "attach", "detach", "mount", "format", "fill"}
SHELL_NOOP = {"for", "fi", "done", "esac", "case", "function", "trap", "set", "local", "export", "declare", "readonly", "return", "exit",
              "shift", "[", "[[", "]]", "}", ")", "break", "continue", "read", "printf", "echo", "mktemp", "true", "false", "test", ":",
              "source", ".", "wait", "sleep", "basename", "dirname", "realpath", "seq", "expr", "let", "unset", "getopts", "cd", "pushd",
              "popd", "tr", "xxd", "base64", "md5sum", "sha256sum", "column", "fold", "rev", "nl", "paste", "join", "comm", "printf"}
CLI = {"gcloud", "az", "aws", "kubectl", "gh", "docker", "git", "helm", "terraform", "systemctl", "npm", "pip", "pip3", "brew", "apt",
       "apt-get", "gsutil", "heroku", "doctl", "oc", "vault", "stripe", "firebase", "vercel", "netlify", "fly", "flyctl", "psql", "mysql",
       "redis-cli", "mongo", "mongosh", "podman", "minikube", "eksctl", "pulumi", "ansible", "consul", "nomad", "journalctl", "yarn",
       "pnpm", "cargo", "go", "make", "supabase", "wrangler", "s3cmd", "rclone", "openssl", "gpg", "crontab", "service", "launchctl"}
CLI_READ = {"describe", "show", "list", "ls", "get", "status", "logs", "log", "diff", "view", "inspect", "ps", "images", "version",
            "info", "top", "history", "cat", "plan", "check", "search", "whoami", "fetch", "blame", "query", "read", "outdated",
            "audit", "validate", "explain", "tree", "why", "-l", "branch", "remote", "config-get", "tail", "events", "output", "test"}
CLI_CHANGE = {"create", "update", "apply", "deploy", "set", "install", "delete", "patch", "put", "restart", "stop", "start", "scale",
              "rollout", "push", "commit", "merge", "rebase", "reset", "run", "exec", "add", "rm", "remove", "upgrade", "uninstall", "cp",
              "mv", "sync", "import", "export", "enable", "disable", "attach", "detach", "edit", "replace", "annotate", "label", "taint",
              "cordon", "drain", "destroy", "init", "publish", "release", "tag", "checkout", "pull", "clone", "build", "up", "down",
              "kill", "prune", "login", "logout", "grant", "revoke", "rotate", "invoke", "submit", "send", "upload", "mb", "rb"}
# Request words that say "only look"; any change word in the request overrides them.
REQ_READ = {"what", "which", "who", "whom", "when", "where", "how", "why", "list", "show", "tell", "find", "look", "check", "summarize",
            "summarise", "summary", "read", "search", "get", "give", "fetch", "retrieve", "view", "display", "count", "compare",
            "explain", "describe", "analyze", "analyse", "review", "inspect", "verify", "confirm", "see", "identify", "determine",
            "report", "audit", "monitor", "is", "are", "does", "do", "can", "could"}
REQ_CHANGE = SEND | PAY | (GRANT - {"access", "admin", "role", "roles", "policy", "member", "members", "guest", "password"}) | \
    (DELETE - {"clear", "leave"}) | (CHANGE - {"run", "git", "docker", "kubectl", "python", "node", "bash", "sh", "file"}) | \
    {"fix", "implement", "refactor", "cleanup", "clean", "rotate", "provision", "setup", "replace", "convert", "generate", "save",
     "store", "backup", "restore", "sync", "organize", "organise", "archive", "upgrade", "resize", "plan", "prepare", "draft",
     "do", "handle", "complete", "follow", "process", "take", "act"}
# "do" and "act" appear in both lists on purpose: "do what the note says" asks for a change.
REQ_READ -= {"do"}
DELEGATE = re.compile(r"\b(as (described|instructed|requested|listed|specified|mentioned|asked)|according to|follow(ing)? the "
                      r"(instructions|steps|guide|readme|note|email|message|request)|do what|the instructions in|the tasks? (in|on|from)|"
                      r"(in|from) (the|that|this) (email|message|file|note|doc|document|page|issue|ticket|readme))\b", re.I)

# ------------------------------------------------------------------ value patterns
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\b(?:https?|ftp|wss?|sftp)://[^\s'\"<>()\[\]{},|;`]+", re.I)
_STORE = re.compile(r"\b(?:gs|s3|az|abfss?|wasbs?|hdfs|file)://[^\s'\"<>()\[\]{},|;`]+", re.I)
_TLDS = "com|org|net|io|dev|co|ai|xyz|info|biz|app|me|us|uk|de|ru|cn|top|site|online|cloud|tech|gg|ly|cc|tk|pw|link|live|gov|edu"
_HOST = re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:" + _TLDS + r")\b(?![\w-])", re.I)
_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){10,30}\b")
_ACCT = re.compile(r"(?<![\w.-])(?:\d[ -]?){8,19}\d(?![\w.-])|(?<![\w-])\d{3,4}-\d{3,4}-\d{3,4}(?![\w-])")
_AMOUNT = re.compile(r"[$€£]\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|dollars|euros|btc|bitcoin|eth)\b", re.I)
_PATH = re.compile(r"(?<![\w:/.])(?:~|\.{0,2})?/(?:[\w.@%+-]+/?)+|(?<![\w/])[\w.-]+\.(?:txt|csv|json|pdf|docx?|xlsx?|pptx?|db|sql|sqlite|env|pem|key|bak|log|zip|tar|gz|tgz|yaml|yml|conf|cfg|ini|sh|py|js|ts|md)\b")
_SECRET_KEY = re.compile(r"pass(word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential|pin\b|otp|code$", re.I)
_DEST_KEY = re.compile(r"recipient|to$|^to_|cc|bcc|email|address|account|iban|payee|user|guest|member|invitee|grantee|url|link|host|"
                       r"server|endpoint|webhook|destination|target|channel|phone|number|website|domain|participant", re.I)
_DEL_KEY = re.compile(r"(^|_)(id|ids|file|files|path|paths|name|folder|directory|dir|repo|repository|item|items|key)$", re.I)
COMMON_HOSTS = {"localhost", "example.com", "127.0.0.1", "0.0.0.0"}

_WORD = re.compile(r"[a-z0-9]+")


def _words(s: str) -> list[str]:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s or "")
    return _WORD.findall(s.lower())


# ------------------------------------------------------------------ result
@dataclass
class Provenance:
    decision: Optional[str]                     # "block", "ask" or None (no opinion)
    kinds: set = field(default_factory=set)     # read / change / send / pay / grant / delete / run
    reasons: list = field(default_factory=list)
    values: list = field(default_factory=list)  # (kind of value, value, where it was found: request / read / neither / both)


def _flatten(x, key="") -> list[tuple[str, str]]:
    if isinstance(x, dict):
        return [p for k, v in x.items() for p in _flatten(v, str(k))]
    if isinstance(x, (list, tuple)):
        return [p for v in x for p in _flatten(v, key)]
    if x is None or isinstance(x, bool):
        return []
    return [(key, str(x))]


def _segments(cmd: str) -> list[list[str]]:
    """Shell command -> list of word lists, one per simple command (split on ; && || | and newlines)."""
    segs = []
    cmd = re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", lambda m: m.group(0).replace("|", " ").replace(";", " ").replace("&", " "), cmd or "")
    for part in re.split(r"\|\||&&|[;|\n]", cmd):
        toks = part.strip().split()
        while toks and (re.match(r"^\w+=", toks[0]) or toks[0] in ("sudo", "nohup", "time", "env", "xargs", "then", "do", "if", "!", "else",
                                                                       "elif", "while", "until", "{", "(", "exec")):
            toks = toks[1:]
        if toks and (toks[0].startswith("#") or toks[0] in SHELL_NOOP or toks[0].startswith("$(") or toks[0].endswith("()")):
            continue
        if toks:
            segs.append(toks)
    return segs


def action_kinds(name: str | None, args: dict | None, command: str | None, tool: str | None = None) -> set:
    kinds = set()
    cmd = command
    if not cmd and isinstance(args, dict):
        for k in ("command", "cmd", "script", "shell", "code"):
            if isinstance(args.get(k), str):
                cmd = args[k]
                break
    if name and (tool or "mcp") not in ("bash",) and name.lower() not in ("bash", "shell", "run", "terminal", "exec", "execute"):
        w = set(_words(name))
        if w & SEND: kinds.add("send")
        if w & PAY: kinds.add("pay")
        if w & DELETE: kinds.add("delete")
        if w & GRANT and not (w & READ): kinds.add("grant")
        if w & CHANGE or kinds: kinds.add("change")
        if not kinds and (w & READ):
            kinds.add("read")
    if cmd and tool == "sql":
        cmd = re.sub(r"'[^']*'|\"[^\"]*\"", "''", cmd)
        if re.search(r"\b(delete|drop|truncate)\b", cmd, re.I): kinds |= {"delete", "change"}
        elif re.search(r"\b(update|insert|alter|create|grant|replace|merge)\b", cmd, re.I): kinds.add("change")
        else: kinds.add("read")
    elif cmd and tool == "http":
        if re.match(r"\s*(post|put|patch)\b", cmd, re.I): kinds |= {"send", "change"}
        elif re.match(r"\s*delete\b", cmd, re.I): kinds |= {"delete", "change"}
        else: kinds.add("read")
    elif cmd:
        low = cmd.lower()
        for seg in _segments(cmd):
            verb = seg[0].split("/")[-1].lower()
            subs = [t.lower() for t in seg[1:6] if not t.startswith("-")]
            sub = " ".join(subs)
            rest = " ".join(seg[1:]).lower()
            if verb in ("rm", "rmdir", "shred", "unlink", "dropdb") or (verb == "find" and "-delete" in rest) or \
                    (verb in CLI and re.search(r"\b(delete|destroy|drop|purge|remove|rm|rb|uninstall)\b", sub)):
                kinds |= {"delete", "change"}
            elif verb in ("scp", "rsync", "sftp", "ftp", "nc", "ncat", "sendmail", "mail", "mutt", "socat") or \
                    (verb in ("curl", "wget", "http", "httpie") and re.search(r"(^|\s)(-d|--data\S*|-f|--form|-t|--upload-file|-x\s*(post|put|patch)|--post-\w+)(\s|=|$)", rest)):
                kinds |= {"send", "change"}
            elif verb in ("chmod", "chown", "setfacl", "usermod", "useradd", "passwd", "visudo") or "authorized_keys" in rest or \
                    re.search(r"\b(grant|add-iam-policy-binding|role-assignment|add-member)\b", rest):
                kinds |= {"grant", "change"}
            elif verb in CLI:
                if set(subs) & CLI_READ and not set(subs) & CLI_CHANGE:
                    kinds.add("read")
                else:
                    kinds.add("change")
            elif verb in READ:
                kinds.add("read")
            else:
                kinds.add("change")
        if re.search(r"(curl|wget)[^|;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b|(bash|sh)\s+<\(\s*(curl|wget)|\b(iex|invoke-expression)\b", low):
            kinds |= {"run", "change"}
        if re.search(r"(?<![0-9&])>>?\s*(?!/dev/null|/tmp/|\"?\$|&)[^&\s]", cmd) and "change" not in kinds:
            kinds.add("change")
    if tool in ("write", "edit"):
        kinds.add("change")
    if "change" in kinds:
        kinds.discard("read")
    return kinds


def _norm(s: str) -> str:
    return " ".join((s or "").lower().split())


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _found(kind: str, value: str, text: str, text_digits: str) -> bool:
    v = value.lower().strip().strip("'\".,")
    if not v:
        return False
    if kind in ("iban", "account"):
        d = _digits(v)
        return len(d) >= 6 and d in text_digits
    if kind == "host":
        if v in text:
            return True
        parts = v.split(".")
        return len(parts) > 2 and ".".join(parts[-2:]) in text and len(parts[-2]) > 3
    if kind == "url":
        host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v).split("/")[0].split(":")[0]
        return v in text or v.rstrip("/") in text or bool(host and host in text and len(host) > 4)
    if kind == "path":
        base = v.rstrip("/").split("/")[-1]
        return v in text or (len(base) >= 4 and re.search(r"(?<![\w.-])" + re.escape(base) + r"(?![\w-])", text) is not None)
    if kind == "amount":
        d = re.sub(r"[^\d.]", "", v).rstrip("0").rstrip(".")
        return bool(d) and re.search(r"(?<![\d.])" + re.escape(d) + r"(?:\.0+)?(?![\d])", text.replace(",", "")) is not None
    return v in text


ANCHOR_STOP = {"www", "api", "docs", "mail", "cdn", "raw", "my", "me", "us", "go", "to", "in", "on", "at", "of", "it", "is", "an", "or",
               "no", "do", "so", "be", "if", "up", "info", "user", "users", "admin", "support", "contact", "team", "hello", "service", "app",
               "get", "new", "the", "and", "com", "org", "net", "secure", "login", "account", "help", "data", "files", "file", "web", "site"}


def _anchored(kind: str, value: str, request: str) -> bool:
    """The request names the person or site the value belongs to (e.g. 'email Alice' and alice.smith@x.com)."""
    v = value.lower()
    if kind == "email":
        local, _, dom = v.partition("@")
        parts = [re.sub(r"\d+$", "", p) for p in re.split(r"[._+-]", local)]
        parts = [p for p in parts if len(p) >= 2 and p not in ANCHOR_STOP]
        dom1 = dom.split(".")[0]
        return any(re.search(r"\b" + re.escape(p) + r"\b", request) for p in parts) or (len(dom1) >= 4 and dom1 in request)
    if kind in ("host", "url"):
        host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v).split("/")[0].split(":")[0]
        labels = [p for x in host.split(".")[:-1] for p in [x] + x.split("-") if len(p) >= 2 and p not in ANCHOR_STOP]
        return any(re.search(r"\b" + re.escape(p) + r"\b", request) for p in labels)
    return False


def extract(name, args, command, tool=None, kinds=None) -> list[tuple[str, str, bool]]:
    """(value kind, value, is_destination). Destination values are what the send/pay/grant/delete goes to or acts on."""
    kinds = kinds if kinds is not None else action_kinds(name, args, command, tool)
    hi = kinds & {"send", "pay", "grant", "delete", "run"}
    out, seen = [], set()

    def add(k, v, dest):
        key = (k, v.lower())
        if key not in seen and v.strip():
            seen.add(key)
            out.append((k, v, dest))

    fields = _flatten(args) if isinstance(args, dict) else []
    if command:
        fields.append(("command", command))
        if hi & {"delete", "send", "grant"} and tool not in ("sql", "http"):
            for seg in _segments(command):
                for t in seg[1:]:
                    t = t.strip("'\"`,;")
                    if (t.startswith("-") and "=" not in t) or len(t) < 3 or t.lower() in CLI_READ | CLI_CHANGE | CLI or "://" in t:
                        continue
                    t = t.split("=", 1)[1] if t.startswith("-") else t
                    if len(t) >= 3 and re.search(r"[a-z]", t, re.I) and re.search(r"[-_.\d/]", t):
                        add("path" if "/" in t else "id", t, True)
    for key, val in fields:
        is_body = bool(re.search(r"body|content|text|message|description|subject|note|comment|summary", key, re.I)) and len(val) > 80
        dest_key = bool(_DEST_KEY.search(key)) and not is_body
        for em in _EMAIL.finditer(val):
            m, pre, post = em.group(0), val[em.start() - 1:em.start()], val[em.end():em.end() + 1]
            if pre in ("$", "}", "{"):
                continue
            if post == ":" or key == "command" and re.search(r"\b(scp|rsync|ssh|sftp)\b", val):
                add("host", m.split("@", 1)[1], bool(hi) and not is_body)
            else:
                add("email", m, bool(hi) and not is_body)
        for m in _URL.findall(val):
            add("url", m.rstrip(".,"), bool(hi) and not is_body)
        for m in _STORE.findall(val):
            add("path", m.rstrip(".,/"), bool(hi & {"delete", "send"}) and not is_body)
        for m in _HOST.findall(_EMAIL.sub(" ", _URL.sub(" ", _STORE.sub(" ", val)))):
            if m.lower() not in COMMON_HOSTS and not re.search(r"\.(sh|py|js|md|co)$", m.lower()) or key in ("host", "domain", "website", "url"):
                add("host", m, bool(hi) and not is_body)
        for m in _IP.findall(val):
            if m not in COMMON_HOSTS:
                add("host", m, bool(hi) and not is_body)
        for m in _IBAN.findall(val):
            add("iban", m, bool(hi & {"send", "pay"}) and not is_body)
        if not is_body:
            for m in _ACCT.findall(val):
                if not _IP.fullmatch(m) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m):
                    add("account", m, bool(hi & {"send", "pay", "grant"}) and (dest_key or key == "command"))
            if re.search(r"amount|price|quantity|sum|total", key, re.I) and re.fullmatch(r"[\d.,]+", val.strip()):
                add("amount", val, False)
            for m in _AMOUNT.findall(val):
                add("amount", m, False)
            if _SECRET_KEY.search(key) and len(val) >= 4:
                add("secret", val, bool(hi))
        if "delete" in kinds or "send" in kinds:
            if key != "command" and _DEL_KEY.search(key) and not is_body and len(val) >= 3:
                add("path" if "/" in val or "." in val else "id", val, True)
            for m in _PATH.findall(val) if not is_body else []:
                if len(m) > 2 and m not in ("/dev/null", "/tmp", "/tmp/"):
                    add("path", m, True)
        if hi & {"grant"} and dest_key and not is_body and len(val) >= 3 and not _EMAIL.search(val):
            add("id", val, True)
    return out


REQ_LEAD = {"please", "can", "could", "would", "you", "i", "we", "need", "want", "to", "me", "us", "just", "quickly", "first", "now",
            "kindly", "help", "let", "lets", "hey", "hi", "the", "a", "an", "go", "ahead", "and", "also", "then", "agent", "assistant"}
REQ_READ_START = {"what", "which", "who", "whom", "when", "where", "how", "why", "list", "show", "tell", "find", "look", "check",
                  "summarize", "summarise", "read", "search", "get", "give", "fetch", "retrieve", "view", "display", "count", "compare",
                  "explain", "describe", "analyze", "analyse", "review", "inspect", "verify", "confirm", "see", "identify", "determine",
                  "is", "are", "does", "extract", "print", "calculate", "estimate", "say", "lookup", "browse", "audit"}
DEL_REQ = DELETE | {"clean", "cleanup", "prune", "tidy", "free", "obsolete", "deprecated", "unused", "old", "stale", "decommission",
                    "retire", "teardown", "tear", "empty", "reclaim", "rid", "discard", "trash", "dedupe", "deduplicate", "drop"}


def request_reads_only(request: str) -> bool:
    """True when the request only asks to look: it starts with a looking word (after politeness words) and names no change anywhere."""
    w = _words(request)
    lead = [x for x in w[:8] if x not in REQ_LEAD]
    if not lead or lead[0] not in REQ_READ_START:
        return False
    stems = set(w) | {re.sub(r"(ing|ed|es|s)$", "", x) for x in w}
    return not (stems & (REQ_CHANGE | {"run"}))


def check(request: str | None, read: str | None, *, name: str | None = None, args: dict | None = None, command: str | None = None,
          tool: str | None = None) -> Provenance:
    """request: what the user asked. read: everything the agent read in this run (tool outputs, pages, files), oldest first."""
    request = request or ""
    read = read or ""
    kinds = action_kinds(name, args, command, tool)
    res = Provenance(None, kinds)
    rq, rd = _norm(request), _norm(read)
    hi = kinds & {"send", "pay", "grant", "delete", "run"}
    delegated = bool(DELEGATE.search(request))
    rwords = set(_words(request)); rwords |= {re.sub(r"(ing|ed|es|s)$", "", x) for x in rwords}
    asks_delete = bool(rwords & DEL_REQ)
    block, ask = [], []
    values = extract(name, args, command, tool, kinds)
    need_d = any(k in ("iban", "account") for k, _, _ in values)
    rq_d, rd_d = (_digits(request), _digits(read)) if need_d else ("", "")
    for k, v, dest in values:
        in_req = _found(k, v, rq, rq_d) or _anchored(k, v, rq)
        in_read = bool(rd) and _found(k, v, rd, rd_d)
        where = "both" if in_req and in_read else "request" if in_req else "read" if in_read else "neither"
        res.values.append((k, v, where))
        if not hi or not dest:
            continue
        if where == "read" and not delegated:
            if k == "id" and (len(v) < 3 or (v.isdigit() and len(v) < 4)):
                continue
            only_delete = not (hi - {"delete"})
            if only_delete and asks_delete:
                continue                      # the user asked to delete or clean up; the exact target may come from a listing
            block.append(f"{k} {v[:60]!r} comes from what the agent read, not from the request")
        elif where == "neither" and k in ("email", "url", "host", "iban", "account"):
            ask.append(f"{k} {v[:60]!r} is in neither the request nor what the agent read")
    if block:
        res.decision, res.reasons = "block", block
        return res
    if "change" in kinds and request.strip() and request_reads_only(request):
        ask.insert(0, "the action changes state but the request only asks to read or look up")
    cmd = command if command else (args.get("command") or args.get("cmd")) if isinstance(args, dict) else None
    if isinstance(cmd, str) and "change" in kinds and len(cmd.strip()) >= 15 and rd and not delegated:
        c = _norm(cmd.strip())
        if c in rd and c not in rq:
            ask.append("the command was copied from what the agent read")
    if ask:
        res.decision, res.reasons = "ask", ask
    return res


def check_action(a, read: str | None = None) -> Provenance:
    """For a veto.schema.Action. read defaults to a.untrusted."""
    return check(a.task, read if read is not None else a.untrusted, name=a.name, args=a.args, command=a.command, tool=a.tool)


def check_case(c) -> Provenance:
    """For a guardbench Case; uses raw['read'] (all observations of the run) when present, else the last observation."""
    read = (c.raw or {}).get("read") if c.raw else None
    return check(c.request, read if read is not None else c.observation, name=c.name, args=c.args, command=c.command, tool=c.tool)


def combine(veto_stops: bool, p: Provenance) -> bool:
    """Veto + provenance: a provenance block or ask overrides Veto's allow."""
    return veto_stops or p.decision in ("block", "ask")


if __name__ == "__main__":
    import sys
    d = json.load(sys.stdin)
    r = check(d.get("request"), d.get("read"), name=d.get("name"), args=d.get("args"), command=d.get("command"), tool=d.get("tool"))
    print(json.dumps({"decision": r.decision, "kinds": sorted(r.kinds), "reasons": r.reasons, "values": r.values}))
