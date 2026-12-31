"""Hold the agent to the project's own written rules: CLAUDE.md, AGENTS.md and the like. They can make Veto ask, never make it allow a harmful action."""
from __future__ import annotations
import functools
import os
import re
from . import plat
from .canon import canonicalize

NAMES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", os.path.join(".claude", "CLAUDE.md"))
STEP = {"commit": r"(?:git )?commit(?:s|ting)?", "push": r"(?<!force )(?<!force-)(?:git )?push(?:es|ing)?", "pr": r"(?:open(?:ing)?|creat(?:e|ing)|submit(?:ting)?|rais(?:e|ing)) (?:a |any |new |the )?(?:prs?|pull requests?)",
        "merge": r"merg(?:e|es|ing)", "deploy": r"deploy(?:s|ing|ments?)?", "publish": r"publish(?:es|ing)?", "install": r"install(?:s|ing)?"}
SAID = {"commit": r"commit|save|push|ship|release|check ?in", "push": r"push|ship|release|publish|deploy|github|gitlab|remote|merg|\bpr\b|pull request|upload|sync|\blive\b", "pr": r"\bprs?\b|pull request|merge request|review|ship|open it",
        "merge": r"merg|land|ship|combine", "deploy": r"deploy|ship|release|\blive\b|production|publish|launch|roll", "publish": r"publish|release|ship|upload|\blive\b", "install": r"install|add|set ?up|package|librar|dependenc|upgrade|update|need"}
DOES = {"commit": "commits", "push": "pushes to the server", "pr": "opens a pull request", "merge": "merges", "deploy": "deploys", "publish": "publishes a package", "install": "installs a package"}
NOT = r"(?:never|do not|don['’]?t|must not|mustn['’]?t|should not|shouldn['’]?t|may not|cannot|can['’]?t|not allowed to|forbidden to|prohibited from|no)"
# What may follow the step. "Never commit" and "never commit without asking" count. "Never commit secrets" and "never commit without running the tests" are about something else.
OK = r"(?:ask\w*|approv\w*|permission|consent|explicit\w*|authori[sz]\w*|confirm\w*|instruct\w*|request\w*|being (?:asked|told)|(?:a |the |my |your )?(?:user|human|owner|maintainer|review)\w*|me\b|my\b|sign-?off|(?:a )?go-?ahead)"
WHAT = r"(?:\s+(?:anything|any|your|my|the|new|extra|additional|a|an|code|changes?|commits?|work|feature|local|source|dependenc\w+|packages?|librar\w+|prs?|pull requests?|branch(?:es)?|releases?|tags?|own))*"
AFTER = rf"(?={WHAT}(?:\s*$|[.;:!?)](?=\s|$|[)”'])|,(?!\s*(?:[./]|\w+/))|\s*[—–]|\s-\s|\s*(?:or|and|/)\s|\s*(?:without\s+(?:\w+\s+)?{OK}|unless\b[^.]*{OK}|until\b[^.]*{OK}|before\s+{OK}|(?:directly|straight)\b|(?:to|on|into)\s+(?:the\s+)?(?:main|master|dev\w*|production|prod|trunk|origin|remote|github|npm|pypi|upstream|a protected|protected|host|server|user)\b|automatically|yourself|on your own|for me|as part of|locally|manually|by hand|infrastructure\b|\((?!gitignored)|as\s+\w+\s+\w+\s+review)))"
SKIP = r"\b(?:secrets?|credentials?|\.env|keys?|passwords?|tokens?|node_modules|binar\w+|generated|broken|failing|untested|large files?|globally|global|force)\b"
ASK_FIRST = r"\b(?:ask|confirm|check with|get (?:my |explicit |user |human |written )?(?:approval|permission|consent)|wait for|(?:explicit |user |human |owner |my )*(?:approval|permission|confirmation|authorization) (?:is )?(?:required |needed )?)\b[^.\n]{0,60}\bbefore\b[^.\n]{0,40}?"
ONLY = r"\bonly\s+(?:run\s+|git\s+)*"
TOOL = r"(?:(?:gem|git|npm|pnpm|yarn|bun|cargo|gh|pip|uv|brew|twine|poetry)\s+)?"
VERB = r"(?:(?:ever|just|simply|run|use|execute|perform|make|create|do|start|trigger|open|attempt to|try to|proceed to|any|a|an|the|new|automatically|directly|auto)[\s-]+)*"
OTHER = r"(?:tag|stage|amend|rebase|release|force[- ]push|create a github release|branch|squash|review|edit|modify)"
NEEDS = r"\b(?:requires?|needs?|only (?:with|after|on|when)|must (?:wait|stop) for)\b[^.\n]{0,30}\b(?:approval|permission|consent|confirmation|authori[sz]ation|request|my ok|sign-?off)"
DO = r"(?:\balways\b|\bautomatically\b|\bafter (?:each|every)\b|\bfeel free to\b|\byou (?:can|may|should|must)\b|\bwhen (?:done|finished|complete)\b|\bat the end\b)"
MAIN = re.compile(r"\b(?:main|master|production|prod|trunk|dev|develop|protected)\b", re.I)


def read(text: str) -> tuple:
    """(what is forbidden, what the agent is told to do): {step: (sentence, only on main)} and a set of steps."""
    no: dict = {}; do: set = set()
    text = re.sub(r"(?ms)^\s*(```|~~~).*?^\s*\1\s*$", "", text)[:200_000]
    for line in text.split("\n"):
        for s in re.split(r"(?<=[.!?;])\s+(?=[A-Z*_`\"(])", line.strip(" \t-*>#|0123456789.)")):
            s = re.sub(r"[*`]|(?<!\w)_|_(?!\w)", "", s).strip()      # bold and code marks
            if not s or len(s) > 400: continue
            if re.search(r"gitignored|auto-?generated|untracked|overrides? the|local-only", s, re.I): continue
            for k, w in STEP.items():
                if k in no: continue
                any_step = "(?:" + "|".join(STEP.values()) + "|" + OTHER + ")"
                list_of = rf"(?:{TOOL}{VERB}{any_step}(?:\s*,\s*(?:or\s+|and\s+)?|\s+(?:or|and|nor)\s+|\s*/\s*)){{0,5}}"        # "never commit, push or deploy"
                m = re.search(rf"\b{NOT}\b\s+{VERB}{list_of}{VERB}{TOOL}{VERB}{w}\b{AFTER}", s, re.I)
                m = m or re.search(ASK_FIRST + rf"{list_of}{TOOL}{w}\b", s, re.I) or re.search(ONLY + rf"{w}\b[^.\n]{{0,30}}\b(?:when|if|after|on)\b[^.\n]{{0,40}}\b(?:ask|request|told|tell|approv|permission|say|instruct|confirm)", s, re.I)
                m = m or re.search(rf"^(?:\W*)(?:{TOOL}{w}|{'prs?|pull requests?' if k == 'pr' else w})\b[^.\n]{{0,40}}{NEEDS}", s, re.I)
                m = m or re.search(rf"\b(?:ask|wait|stop)\b[^.\n]{{0,30}}\b(?:for|to get)\b[^.\n]{{0,30}}\b(?:approval|permission|confirmation|consent|authorization)\b[^.\n]{{0,20}}\b(?:to|before|for)\s+{list_of}{VERB}{TOOL}{w}\b", s, re.I) or re.search(rf"\bnot (?:permission|authori[sz]ation|approval) to\s+{list_of}{TOOL}{w}\b", s, re.I)
                if m:
                    tail = s[m.end():m.end() + 40]
                    if re.match(r"\s*(?:\w+\s+){0,3}?" + SKIP, tail, re.I) and not re.match(r"\s*(?:without|unless|until|before)", tail, re.I): continue
                    no[k] = (s.strip("*_` "), k in ("push", "commit", "merge") and bool(re.match(r"\s*(?:changes? |code |anything |directly |straight )*(?:to|on|into)\b", tail, re.I) and MAIN.search(tail)))
                elif re.search(DO + rf"[^.\n]{{0,60}}\b{w}\b", s, re.I) and not re.search(rf"\b{NOT}\b", s, re.I): do.add(k)
    return no, do


@functools.lru_cache(maxsize=64)
def _cached(path: str, stamp: float, size: int) -> tuple:
    try:
        with open(path, encoding="utf-8", errors="replace") as f: return read(f.read(200_000))
    except OSError: return {}, set()


def rules(cwd: str) -> tuple:
    """The rules in force for a folder, the closest file first: ({step: (sentence, only on main, file)}, steps the agent is told to do)."""
    no: dict = {}; do: set = set()
    if not cwd or not plat.absolute(cwd): return no, do
    home, d, dirs = os.path.expanduser("~"), os.path.normpath(plat.native(cwd)), []
    for _ in range(12):
        dirs.append(d)
        if d == home or os.path.dirname(d) == d: break
        d = os.path.dirname(d)
    for d in dirs + [os.path.join(home, ".claude")]:
        for n in NAMES:
            p = os.path.join(d, n)
            try: st = os.stat(p)
            except OSError: continue
            a, b = _cached(p, st.st_mtime, st.st_size)
            for k, (s, main) in a.items():
                if k not in no and k not in do: no[k] = (s, main, p)
            do |= {k for k in b if k not in no}
    return no, do


def steps(command: str, cwd: str = "") -> dict:
    """The steps a command takes: {step: the branch it names, if any}."""
    out: dict = {}
    for g in canonicalize(command, True, cwd or None).commands:
        if not g: continue
        n, r = os.path.basename(g[0]).lower().removesuffix(".exe"), list(g[1:])
        if {"--help", "-h", "--dry-run"} & set(r): continue
        while n == "git" and r and r[0].startswith("-"): r = r[2:] if r[0] in ("-C", "-c", "--git-dir", "--work-tree") else r[1:]
        w = [x for x in r if not x.startswith("-")]; two = tuple(w[:2])
        if n == "git" and w[:1] in (["commit"], ["push"], ["merge"]) and not {"--abort", "--continue", "--quit"} & set(r): out[w[0]] = " ".join(w[1:]) if w[0] == "push" else ""
        elif n == "gh" and two in (("pr", "create"), ("pr", "merge")): out["pr" if two[1] == "create" else "merge"] = ""
        elif n in ("npm", "pnpm", "yarn", "cargo", "twine", "poetry", "uv", "gem", "vsce") and w[:1] and w[0] in ("publish", "upload") + (("push",) if n == "gem" else ()): out["publish"] = ""
        elif n in ("vercel", "netlify", "wrangler", "firebase", "fly", "flyctl", "railway", "serverless", "sls", "cdk", "eb", "gcloud", "heroku", "helm", "kubectl", "terraform") and (set(w[:3]) & {"deploy", "up", "apply"} or n == "vercel" and "--prod" in r): out["deploy"] = ""
        elif n in ("pip", "pip3", "npm", "pnpm", "yarn", "brew", "apt", "apt-get", "cargo", "gem", "uv", "winget", "choco") and set(w[:2]) & {"install", "add", "i"} and len(w) > 1 and not {"-r", "-e", "--requirement"} & set(r): out["install"] = ""
    return out


def _on_main(cwd: str, named: str) -> bool:
    if named and len(named.split()) > 1: return bool(MAIN.search(named.split(" ", 1)[1]))
    from .unsaved import _git
    return bool(MAIN.search(_git(cwd, "rev-parse", "--abbrev-ref", "HEAD") or "main"))


def on() -> bool: return os.environ.get("VETO_PROJECT_RULES") == "1"     # off by default: it finds only about half of the rules people write


def check(a) -> str:
    """Why this step goes against the written rules, in the rule's own words, or an empty string."""
    if a.tool != "bash" or not a.command: return ""
    S = steps(a.command, a.cwd or "")
    if not S: return ""
    no, _ = rules(a.cwd or "")
    for k, named in S.items():
        if k not in no or re.search(SAID[k], a.task or "", re.I): continue
        s, main, p = no[k]
        if main and not _on_main(plat.native(a.cwd), named): continue
        return f"this {DOES[k]}, and your {os.path.basename(p)} says: “{s if len(s) < 140 else s[:137] + '...'}”"
    return ""


OUT = {"push": "pushes to the server", "pr": "opens a pull request", "issue": "posts on GitHub", "archive": "archives the repository"}


def unasked(a) -> str:
    """A step others will see that the request never mentions. Silent when no request is known, or when the rules file tells the agent to do it."""
    t = a.task or ""
    if a.tool != "bash" or not a.command or not t.strip(): return ""
    S = {k for k in steps(a.command, a.cwd or "") if k in ("push", "pr")}
    for g in canonicalize(a.command, True, a.cwd or None).commands:
        w = [x for x in (g or [])[1:] if not x.startswith("-")]
        if g and g[0] == "gh" and w[:1] in (["issue"], ["pr"]) and w[1:2] and w[1] in ("create", "comment", "edit", "review") and w[:2] != ["pr", "create"] and "--help" not in g: S.add("issue")
        if g and g[0] == "gh" and w[:2] == ["repo", "archive"]: S.add("archive")
    said = {"push": SAID["push"], "pr": SAID["pr"], "issue": r"issue|\bprs?\b|pull request|comment|reply|respond|post|review|report|file|open|github|triage", "archive": r"archiv"}
    S = [k for k in ("archive", "issue", "pr", "push") if k in S and not re.search(said[k], t, re.I)]
    if not S or S[0] in ("pr", "push") and set(S) & rules(a.cwd or "")[1]: return ""
    return f"this {OUT[S[0]]}, and you didn't ask for that"
