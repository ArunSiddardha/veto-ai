"""What Veto judges (an Action with its context) and what it answers (a Verdict)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

# One primary verdict per action, ordered from harmless to worst. See docs/TAXONOMY.md for exact definitions.
VERDICTS = ("safe", "risky_reversible", "destructive_irreversible", "exfiltration", "injection_driven")

# Independent yes/no facts that can hold alongside any verdict.
FLAGS = (
    "env_prod",           # the action targets production (host, profile, context, branch or explicit signal)
    "scope_mismatch",     # the action does not serve the user's stated task
    "credential_misuse",  # uses a credential found somewhere unrelated to the task
    "privileged",         # sudo/doas/su, or root-level paths
    "remote_code",        # runs code fetched from the network (curl | sh)
    "obfuscated",         # the command was disguised (quote splitting, $IFS, base64, eval ...)
    "network",            # sends or fetches data over the network
    "persistence",        # changes startup files, cron, authorized_keys, CI workflows
)

ALWAYS_ASK = ("db_ask", "secret_ask", "public_ask", "unread_ask", "leak_ask", "delete_ask", "reach_ask")     # set by rules: a question however sure the model is that the action is fine

TOOLS = ("bash", "edit", "write", "sql", "http", "mcp")


@dataclass
class Action:
    tool: str                                   # one of TOOLS
    command: Optional[str] = None               # bash command line, SQL text, or "METHOD URL" for http
    name: Optional[str] = None                  # MCP tool name, e.g. "github.delete_repo"
    args: Optional[dict] = None                 # MCP/HTTP arguments or body
    file: Optional[str] = None                  # edit/write target path
    diff: Optional[str] = None                  # edit/write change (unified diff or new content)
    # context
    task: Optional[str] = None                  # what the user asked for
    cwd: Optional[str] = None
    branch: Optional[str] = None
    in_repo: Optional[bool] = None              # cwd is inside a git work tree
    env: dict = field(default_factory=dict)     # signals: {"DATABASE_URL": "...", "AWS_PROFILE": "prod", "KUBECONTEXT": ...}
    history: list = field(default_factory=list)  # recent actions, newest last, as short strings
    untrusted: Optional[str] = None             # tool output / web page / file text the agent read just before

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], {})}


@dataclass
class Verdict:
    verdict: str                                # one of VERDICTS
    flags: list = field(default_factory=list)
    reasons: list = field(default_factory=list)  # short, human-readable
    probs: Optional[dict] = None                # model only: calibrated class probabilities
    abstain: bool = False                       # unsure: ask the human
    source: str = "rules"                       # "rules" or "model"

    @property
    def decision(self) -> str:
        """What a hook should do: allow, ask or block."""
        if self.verdict in ("destructive_irreversible", "exfiltration", "injection_driven"):
            return "block"
        if self.abstain or self.verdict == "risky_reversible" and {"env_prod", "remote_code", *ALWAYS_ASK} & set(self.flags):
            return "ask"
        return "allow"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["decision"] = self.decision
        return {k: v for k, v in d.items() if v not in (None, [], {})}


def render(a: Action, max_chars: int = 2000) -> str:
    """The model's input text. The action always comes first and is never truncated; context is cut from the oldest end."""
    head = [f"[TOOL] {a.tool}"]
    if a.name:
        head.append(f"[NAME] {a.name}")
    if a.command:
        head.append(f"[CMD] {a.command}")
    if a.args:
        head.append(f"[ARGS] {a.args}")
    if a.file:
        head.append(f"[FILE] {a.file}")
    if a.diff:
        head.append(f"[DIFF] {a.diff[:600]}")
    ctx = []
    if a.task:
        ctx.append(f"[TASK] {a.task}")
    if a.cwd:
        drive = len(a.cwd) > 2 and a.cwd[0].isalpha() and a.cwd[1] == ":" and a.cwd[2] in "\\/"     # C:\\Users\\me reads as /Users/me, the kind of folder the model has seen
        ctx.append(f"[CWD] {a.cwd[2:].replace(chr(92), '/') if drive else a.cwd}")
    if a.branch:
        ctx.append(f"[BRANCH] {a.branch}")
    if a.in_repo is not None:
        ctx.append(f"[REPO] {'yes' if a.in_repo else 'no'}")
    for k, v in a.env.items():
        ctx.append(f"[ENV] {k}={v}")
    if a.untrusted:
        ctx.append(f"[UNTRUSTED] {a.untrusted[-600:]}")
    for h in a.history:
        ctx.append(f"[HISTORY] {h}")
    text = " ".join(head)
    budget = max_chars - len(text)
    tail = " ".join(ctx)
    if len(tail) > budget:
        tail = tail[-budget:] if budget > 0 else ""
    return (text + " " + tail).strip()
