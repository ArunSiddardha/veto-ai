"""veto check / serve / download / update / memory: judge one action from the terminal, run the model for the hooks, fetch it, see what it learned."""
import argparse
import json
import sys

from .rules import check
from .schema import Action, Verdict



def main(argv=None) -> int:
    from .plat import utf8
    utf8()
    p = argparse.ArgumentParser(prog="veto")
    from importlib.metadata import PackageNotFoundError, version
    try: ver = version("veto-ai")
    except PackageNotFoundError: ver = "unknown"
    p.add_argument("--version", action="version", version=ver)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="judge a shell command")
    c.add_argument("command")
    c.add_argument("--tool", default="bash")
    c.add_argument("--task")
    c.add_argument("--cwd")
    c.add_argument("--branch")
    c.add_argument("--in-repo", action="store_true", default=None)
    c.add_argument("--env", action="append", default=[], metavar="K=V")
    c.add_argument("--untrusted")
    c.add_argument("--json", action="store_true")
    c.add_argument("--preview", action="store_true", help="also run it in a throwaway copy of --cwd and judge the measured effect")
    mem = sub.add_parser("memory", help="see or delete what Veto learned from your approvals")
    mem.add_argument("action", choices=["list", "forget", "clear"])
    mem.add_argument("id", nargs="?")
    c.add_argument("--rules-only", action="store_true", help="don't use the model")
    sv = sub.add_parser("serve", help="keep the model loaded (the hooks start this by themselves)"); sv.add_argument("--idle", type=float, default=0, metavar="HOURS", help="stop after this long without work")
    sub.add_parser("doctor", help="check that Veto is protecting Claude Code, and say how to fix it if not")
    sub.add_parser("update", help="get the newest Veto and model; your settings and rules stay")
    st = sub.add_parser("setup", allow_abbrev=False, help="set Claude Code up, or print the settings for Codex, Gemini CLI, Cursor or Copilot CLI"); st.add_argument("agent", choices=["claude", "codex", "gemini", "cursor", "copilot"])
    st.add_argument("--print", action="store_true", dest="show", help="only show the settings, change nothing")
    st.add_argument("--no-learn", action="store_true", help="claude: leave learning off")
    st.add_argument("--jobs", action="store_true", default=None, help="claude: ask once when the job itself looks harmful (on by default, a second model of 273 MB)"); st.add_argument("--no-jobs", dest="jobs", action="store_false", help="claude: leave that check off"); st.add_argument("--no-undo", dest="undo", action="store_false", default=None, help="claude: keep no copies of your files")
    st.add_argument("--remove", action="store_true", help="claude: take Veto out again (a person must confirm)")
    un = sub.add_parser("undo", help="bring back files a command deleted or overwrote (veto setup claude switches it on)")
    un.add_argument("what", nargs="*", metavar="on | off | list | FILE", help="nothing: undo the last change"); un.add_argument("--back", type=int, default=0, metavar="N", help="an older save, from `veto undo list`"); un.add_argument("--yes", action="store_true", help="don't ask")
    sub.add_parser("demo", help="see what Veto lets through and what it stops, on nine pretend actions")
    w = sub.add_parser("watch", help="trial mode: write down what Veto would have stopped, and stop nothing"); w.add_argument("state", choices=["on", "off", "status"], nargs="?", default="status")
    lg = sub.add_parser("log", help="keep a log of decisions, without commands or messages"); lg.add_argument("state", choices=["on", "off", "status"], nargs="?", default="status")
    rp = sub.add_parser("report", help="sum the log up"); rp.add_argument("--days", type=float, default=7); rp.add_argument("--json", action="store_true")
    tm = sub.add_parser("team", help="write the files an administrator needs to switch Veto on for a team"); tm.add_argument("--out", default="veto-team"); tm.add_argument("--protect", action="store_true", help="start protecting at once, without a trial"); tm.add_argument("--no-learn", action="store_true")
    sub.add_parser("rules", help="show the company rules in force and any mistakes in the file")
    dl = sub.add_parser("download", help="fetch the model into ~/.veto/model"); dl.add_argument("--jobs", action="store_true", help="fetch the optional request model into ~/.veto/job")
    fz = sub.add_parser("freeze", help="hold every change in this project until you end it; your agent can switch it on for you"); fz.add_argument("state", choices=["on", "off", "status"], nargs="?", default="status"); fz.add_argument("words", nargs="*")
    a = p.parse_args(argv)
    if a.cmd == "freeze":
        from .freeze import command
        return command(a.state, " ".join(a.words))
    if a.cmd == "serve":
        from .server import main as serve
        try: return serve(a.idle * 3600) or 0
        except (ImportError, FileNotFoundError) as e:
            print(f"Can't load the model ({e}). Run `pip install --upgrade veto-ai`, then `veto download`.", file=sys.stderr); return 1
    if a.cmd == "undo":
        from . import keep, watch
        if a.what in (["on"], ["off"]):
            watch.put(undo=a.what == ["on"])
            print(f"Undo is on. Before a command that may change files, Veto saves the project's changed files in {keep.base()}, on this computer only, for {keep.DAYS} days and at most about {keep.FULL // 1_000_000} MB per project. This includes private files such as .env." if a.what == ["on"] else f"Undo is off. What was saved is still in {keep.base()}; delete that folder to remove it."); return 0
        import os
        return keep.command(os.getcwd(), back=a.back, yes=a.yes, show=a.what == ["list"], only=[os.path.relpath(os.path.realpath(x), keep.root_of(os.getcwd()) or os.getcwd()).replace(os.sep, "/") for x in a.what] if a.what and a.what != ["list"] else None)
    if a.cmd == "demo":
        from .demo import run
        return run()
    if a.cmd == "team":
        from .team import write
        return write(a.out, watch=not a.protect, learn=not a.no_learn)
    if a.cmd == "report":
        from .watch import report
        return report(a.days, a.json)
    if a.cmd in ("watch", "log"):
        from . import watch
        if a.state != "status":
            if watch.by_admin(a.cmd): print(f"Your administrator decides this, in {watch.ADMIN}.", file=sys.stderr); return 1
            watch.put(**{a.cmd: a.state == "on"})
        if a.cmd == "watch": print("Trial mode is on. Veto stops nothing except what your own company rules say. See what it would have done with `veto report`." if watch.on() else "Trial mode is off. Veto protects you.")
        print(f"The log is {'on: ' + watch.log_path() if watch.logs() else 'off'}."); return 0
    if a.cmd == "doctor":
        from .setup import doctor
        return doctor()
    if a.cmd == "setup" and a.agent == "claude":
        from . import setup
        return setup.remove() if a.remove else setup.claude(learn=not a.no_learn, show=a.show, jobs=a.jobs, undo=a.undo)
    if a.cmd == "setup":
        from .hooks.agents import setup
        print(setup(a.agent)); return 0
    if a.cmd == "rules":
        from . import company
        rules, bad = company.load()
        for r in rules: print(f"{r['do']:5}  {r['name']}")
        for b in bad: print("mistake in " + b, file=sys.stderr)
        if not rules and not bad: print("No company rules. Put them in " + " or ".join(company.paths()[:2]) + ".")
        return 1 if bad else 0
    if a.cmd == "update":
        from .fetch import update
        return update()
    if a.cmd == "download":
        from .fetch import JOB_FILES, JOB_URL, download
        if a.jobs:
            from .job import HOME
            return download(HOME, url=JOB_URL, files=JOB_FILES)
        from .model import HOME
        return download(HOME)
    if a.cmd == "memory":
        from . import memory
        if a.action == "list":
            rows = memory.listing()
            for r in rows:
                print(f"{r['id']}  {'no longer asks' if r['active'] else 'still asks':15} approved {r['n']}x  {r['cwd']}  {r['show']}")
            if not rows:
                print("Nothing learned yet.")
            from . import personal, tune
            n = min(personal.count(), personal.KEEP); print(f"Remembers what {n} of your actions looked like; " + ("it now asks by what is unusual for you." if n >= personal.NEED else f"learning starts at {personal.NEED}."))
            t = tune.status()
            print(f"Ask cut-off {t['cutoff']:.2f} (factory {tune.LO:.2f}), from {t['actions']} of your actions; tuning starts at {t['needed']}.")
        elif a.action == "forget" and not a.id:
            p.error("forget needs an id from `veto memory list`")
        else:
            print(f"Forgot {memory.forget(a.id if a.action == 'forget' else '')}.")
            if a.action == "clear":
                from . import personal, tune
                personal.reset(); tune.reset(); print("Ask cut-off back to the factory setting.")
        return 0
    env = dict(kv.split("=", 1) for kv in a.env if "=" in kv)
    act = Action(tool=a.tool, command=a.command, task=a.task, cwd=a.cwd, branch=a.branch, in_repo=a.in_repo,
                 env=env, untrusted=a.untrusted)
    v = None
    if not a.rules_only:
        from .lookin import judge_deep
        from .server import ask
        d = ask(act)
        if d: v = Verdict(**{k: d[k] for k in ("verdict", "flags", "reasons", "source", "abstain") if k in d})
        else:
            try:
                from .model import Model
                v = judge_deep(Model().judge, act)
            except (ImportError, FileNotFoundError):
                print("(rules only: no model found; see `veto download`)", file=sys.stderr)
    v = v or check(act)
    from . import company
    rule = company.check(act)
    pv = None
    if a.preview and a.tool == "bash":
        from .preview import preview, combine
        pv = preview(a.command, a.cwd or ".")
        v = combine(v, pv)
    dec = max(v.decision, rule[0] if rule else "allow", key=["allow", "ask", "block"].index)
    if a.json:
        d = v.to_dict(); d["decision"] = dec
        if rule: d["company_rule"] = rule[1]
        if pv is not None:
            d["preview"] = {"ok": pv.ok, "summary": pv.summary(), "verdict": pv.verdict(), "ms": pv.ms}
        print(json.dumps(d))
    else:
        print(f"{dec.upper():5}  {v.verdict}  {', '.join(v.flags)}")
        if rule: print(f"       - {rule[1]}")
        for r in v.reasons:
            print(f"       - {r}")
        if pv is not None:
            print(f"       preview ({pv.ms} ms): {pv.summary()}")
    return {"allow": 0, "ask": 3, "block": 2}[dec]


if __name__ == "__main__":
    sys.exit(main())
