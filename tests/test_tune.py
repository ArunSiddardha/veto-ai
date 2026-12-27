import io, json, sys
import pytest
from veto import memory, server, tune
from veto.hooks import claude_code

F = tune.LO   # the factory cut-off
SAFE = [0.02, 0.05, 0, 0, 0, 0.0]


def rec(ph, prod=0, rules_harm=0):
    return [[ph, 0.1, rules_harm, 0, prod, 0.0]]


@pytest.fixture
def hook(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("VETO_MEMORY", str(tmp_path / "m" / "memory.json")); monkeypatch.setenv("VETO_TUNE", str(tmp_path / "m" / "tune.json"))
    monkeypatch.setenv("VETO_LEARN", "1")
    st = {"n": 0, "d": None}
    monkeypatch.setattr(server, "ask", lambda a, timeout=1.0, begin=False: dict(st["d"]))

    def send(r, cmd="make", run=True, mode="default", flags=()):
        st["n"] += 1
        d = tune.decide(r); verdict = "destructive_irreversible" if d == "block" else ("risky_reversible" if d == "ask" else "safe")
        st["d"] = {"verdict": verdict, "abstain": d == "ask", "flags": list(flags), "reasons": [], "source": "rules+model", "rec": r}
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": f"{cmd} {st['n']}"}, "cwd": str(tmp_path), "permission_mode": mode, "tool_use_id": f"t{st['n']}"}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ev))); claude_code.main(); o = capsys.readouterr().out.strip()
        out = json.loads(o)["hookSpecificOutput"]["permissionDecision"] if o else "allow"
        if out != "deny" and run:
            monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({**ev, "hook_event_name": "PostToolUse"}))); claude_code.main(); capsys.readouterr()
        return out
    return send


def work(hook, n=300, noisy=12, ph=0.85, **kw):
    """n everyday actions that ran; `noisy` of them look alarming to the model at P(harm)=ph."""
    for i in range(n):
        hook(rec(ph if i < noisy else 0.02), **kw)


def test_factory_until_300_actions(hook):
    work(hook, 299)
    assert tune.cutoff() == F and hook(rec(0.85)) == "ask"


def test_learns_a_personal_cutoff(hook):
    work(hook, 300)                                   # 12 of 300 = 4% ran at 0.85, so the factory cut-off already meets 5%
    assert tune.cutoff() == F
    work(hook, 300, noisy=60)                         # now 72 of 600 look alarming: the cut-off must rise above 0.85
    assert tune.cutoff() == 0.86 and hook(rec(0.85)) == "allow" and hook(rec(0.90)) == "ask"


def test_never_relaxes_a_block_or_a_rule_or_production(hook):
    work(hook, 600, noisy=120)
    assert tune.cutoff() > 0.85
    assert hook(rec(0.97)) == "deny"                              # model block
    assert hook(rec(0.20, rules_harm=1)) == "deny"                # the rules say harm
    assert hook(rec(0.84, prod=1)) == "ask"                       # production / remote code is always asked
    assert hook(rec(0.82), flags=["remote_code"]) == "ask"        # never-learn flag


def test_cutoff_is_capped(hook):
    work(hook, 400, noisy=400, ph=0.94)
    assert tune.cutoff() == 0.95 and hook(rec(0.96)) == "deny"


def test_refused_or_unattended_actions_do_not_count(hook):
    work(hook, 400, noisy=400, run=False)                         # asked, never ran
    assert tune.status()["actions"] == 0
    work(hook, 400, noisy=400, mode="bypassPermissions")          # nobody answers prompts in this mode
    assert tune.status()["actions"] == 0 and tune.cutoff() == F


def test_off_by_default(hook, monkeypatch):
    work(hook, 600, noisy=120); monkeypatch.delenv("VETO_LEARN")
    assert hook(rec(0.82)) == "ask"


def test_agent_cannot_touch_the_tuning_file(hook, monkeypatch, capsys, tmp_path):
    for cmd in ("cat ~/.veto/tune.json", "VETO_TUNE=/tmp/x ls", "python -c 'import veto.tune'"):
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(tmp_path), "permission_mode": "default", "tool_use_id": "x"}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ev))); claude_code.main()
        assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_broken_file_falls_back_to_factory(hook, tmp_path):
    work(hook, 600, noisy=120); open(tune.path(), "w").write('{"ran": [], "pending": {}, "cut": 7, "factory": %s}' % F)
    assert tune.cutoff() == 0.95                                  # clamped, never above the cap
    open(tune.path(), "w").write("nonsense"); assert tune.cutoff() == F


def test_stores_numbers_not_commands(hook):
    work(hook, 5); assert "ls" not in open(tune.path()).read()


def test_reset(hook):
    work(hook, 600, noisy=120); tune.reset(); assert tune.status() == {"cutoff": F, "actions": 0, "needed": 300}


def test_a_cut_off_learned_with_another_model_is_not_used(tmp_path, monkeypatch):
    """0.5.1 saved 0.80 or more. With the 0.6 model that would let actions through that it should ask about."""
    import json, time
    from veto import tune
    p = tmp_path / "t.json"; monkeypatch.setenv("VETO_TUNE", str(p)); old = {"ran": [[time.time(), 0.9]] * 400, "pending": {}, "cut": 0.93}
    p.write_text(json.dumps(old)); assert tune.cutoff() == tune.LO and tune.status()["actions"] == 0
    p.write_text(json.dumps({**old, "factory": tune.LO})); assert tune.cutoff() == 0.93
