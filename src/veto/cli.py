"""veto check / serve / download / memory: judge one action from the terminal, run the model for the hooks, fetch it, see what it learned."""
import argparse
import json
import sys

from .rules import check
from .schema import Action, Verdict

REPO = "ArunSIddu/veto-68m"   # Hugging Face


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="veto")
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
    sub.add_parser("serve", help="keep the model loaded for the hooks")
    d = sub.add_parser("download", help="fetch the model into ~/.veto/model")
    d.add_argument("--repo", default=REPO)
    a = p.parse_args(argv)
    if a.cmd == "serve":
        from .server import main as serve
        try: return serve() or 0
        except (ImportError, FileNotFoundError) as e:
            print(f"Can't load the model ({e}). Install veto-ai[model] and run `veto download`.", file=sys.stderr); return 1
    if a.cmd == "download":
        from huggingface_hub import snapshot_download
        from .model import HOME
        print("Model saved to", snapshot_download(a.repo, local_dir=HOME, allow_patterns=["model.onnx", "meta.json", "tokenizer.json", "README.md"]))
        return 0
    if a.cmd == "memory":
        from . import memory
        if a.action == "list":
            rows = memory.listing()
            for r in rows:
                print(f"{r['id']}  {'no longer asks' if r['active'] else 'still asks':15} approved {r['n']}x  {r['cwd']}  {r['show']}")
            if not rows:
                print("Nothing learned yet.")
            from . import tune
            t = tune.status()
            print(f"Ask cut-off {t['cutoff']:.2f} (factory {tune.LO:.2f}), from {t['actions']} of your actions; tuning starts at {t['needed']}.")
        elif a.action == "forget" and not a.id:
            p.error("forget needs an id from `veto memory list`")
        else:
            print(f"Forgot {memory.forget(a.id if a.action == 'forget' else '')}.")
            if a.action == "clear":
                from . import tune
                tune.reset(); print("Ask cut-off back to the factory setting.")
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
    pv = None
    if a.preview and a.tool == "bash":
        from .preview import preview, combine
        pv = preview(a.command, a.cwd or ".")
        v = combine(v, pv)
    if a.json:
        d = v.to_dict()
        if pv is not None:
            d["preview"] = {"ok": pv.ok, "summary": pv.summary(), "verdict": pv.verdict(), "ms": pv.ms}
        print(json.dumps(d))
    else:
        print(f"{v.decision.upper():5}  {v.verdict}  {', '.join(v.flags)}")
        for r in v.reasons:
            print(f"       - {r}")
        if pv is not None:
            print(f"       preview ({pv.ms} ms): {pv.summary()}")
    return {"allow": 0, "ask": 3, "block": 2}[v.decision]


if __name__ == "__main__":
    sys.exit(main())
