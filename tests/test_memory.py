import io, json, sys, time
import pytest
from veto import memory, server
from veto.hooks import claude_code
from veto.schema import Action, Verdict

ASK = {"verdict": "risky_reversible", "abstain": True}


@pytest.fixture
def hook(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("VETO_MEMORY", str(tmp_path / "m" / "memory.json")); monkeypatch.setenv("VETO_LEARN", "1")
    proj = tmp_path / "proj"; proj.mkdir(); st = {"n": 0, "v": ASK}
    monkeypatch.setattr(server, "ask", lambda a, timeout=1.0, begin=False: dict(st["v"]))

    def send(cmd, approve=True, mode="default", cwd=None, v=ASK, **tool):
        st["n"] += 1; st["v"] = v
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd or proj), "permission_mode": mode, "tool_use_id": f"t{st['n']}", **tool}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ev))); claude_code.main(); o = capsys.readouterr().out.strip()
        d = json.loads(o)["hookSpecificOutput"]["permissionDecision"] if o else "allow"
        if d != "deny" and approve:
            monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({**ev, "hook_event_name": "PostToolUse"}))); claude_code.main(); assert not capsys.readouterr().out
        return d
    send.proj = proj; return send


def test_learns_after_three(hook):
    assert [hook("rm old.txt") for _ in range(5)] == ["ask", "ask", "ask", "allow", "allow"]


def test_off_by_default(hook, monkeypatch):
    monkeypatch.delenv("VETO_LEARN"); assert [hook("rm old.txt") for _ in range(5)] == ["ask"] * 5


def test_refused_is_not_learned(hook):
    assert [hook("rm old.txt", approve=False) for _ in range(6)] == ["ask"] * 6


@pytest.mark.parametrize("mode", ["auto", "bypassPermissions", "dontAsk", None])
def test_only_when_a_person_answers(hook, mode):
    assert [hook("rm old.txt", mode=mode) for _ in range(5)] == ["ask"] * 5


def test_never_unlocks_a_block(hook):
    for _ in range(4): hook("rm old.txt")
    assert hook("rm old.txt", v={"verdict": "destructive_irreversible"}) == "deny"


@pytest.mark.parametrize("flag", ["env_prod", "remote_code"])
def test_never_learns_production_or_remote_code(hook, flag):
    assert [hook("rm old.txt", v={**ASK, "flags": [flag]}) for _ in range(5)] == ["ask"] * 5


def test_other_command_or_folder_still_asks(hook, tmp_path):
    for _ in range(4): hook("rm old.txt")
    assert hook("rm new.txt") == "ask" and hook("rm old.txt ") == "ask" and hook("rm old.txt", cwd=tmp_path) == "ask"


@pytest.mark.parametrize("cmd,f", [("bash go.sh", "go.sh"), ("./go.sh", "go.sh"), ("python3 go.py", "go.py"), ("make all", "Makefile"), ("npm run x", "package.json"), ("ls; bash go.sh", "go.sh")])
def test_changed_script_asks_again(hook, cmd, f):
    (hook.proj / f).write_text("one"); assert [hook(cmd) for _ in range(4)][-1] == "allow"
    (hook.proj / f).write_text("two"); assert hook(cmd) == "ask"


@pytest.mark.parametrize("cmd", ["rm $X", "rm *.log", "cd sub && rm a", "python3 -m tool", "bash missing.sh", "./missing.sh", "rm `cat l`", "X=1 rm a", "sudo rm a", "rm {a,b}", "make -C sub all", "rm ~/a", "npx tool", "ls | xargs rm", "ls\nrm a", "(cd sub; rm a)", "true;./missing.sh", "echo a#b;./missing.sh"])
def test_never_learns_what_can_change(hook, cmd):
    assert [hook(cmd) for _ in range(5)] == ["ask"] * 5


@pytest.mark.parametrize("cmd", ["echo x > ~/.veto/memory.json", "rm -rf ~/.ve''to", "VETO_LEARN=0 ls", "python3 -c 'import veto.memory'"])
def test_agent_cannot_name_the_memory(hook, cmd):
    assert hook(cmd) == "deny"


def test_agent_cannot_write_the_memory(hook):
    assert hook("", tool_name="Write", tool_input={"file_path": memory.path(), "content": "{}"}) == "deny"


def test_expires(hook, monkeypatch):
    for _ in range(4): hook("rm old.txt")
    now = time.time(); monkeypatch.setattr(memory.time, "time", lambda: now + 31 * 86400); assert hook("rm old.txt") == "ask"


def test_untrusted_text_is_never_learned():
    assert memory.key(Action(tool="bash", command="rm a", cwd="/tmp", untrusted="page")) is None


def test_private_list_and_forget(hook, capsys):
    from veto.cli import main
    import os
    for _ in range(3): hook("deploy --token abc123 x")
    r = memory.listing()[0]; assert r["active"] and "abc123" not in r["show"] and (os.name == "nt" or oct(os.stat(memory.path()).st_mode & 0o777) == "0o600")
    main(["memory", "forget", r["id"]]); assert memory.listing() == []


def test_broken_file_means_ask(hook):
    for _ in range(4): hook("rm old.txt")
    open(memory.path(), "w").write("nonsense"); assert hook("rm old.txt") == "ask"


def test_no_command_text_is_saved(hook):
    for c in ("deploy --to ZEBRA /Users/me/ZEBRA.txt", "git push origin ZEBRA", "python3 -c 'print(\"ZEBRA\")'", "FOO=ZEBRA make all"):
        for _ in range(2): hook(c)
    text = open(memory.path()).read(); assert "ZEBRA" not in text and "print(" not in text and memory.listing()


def test_text_saved_by_older_versions_is_cleared(hook):
    import json
    hook("deploy x"); d = json.load(open(memory.path())); k = next(iter(d["learned"])); d["learned"][k]["show"] = "deploy ZEBRA --to /srv/ZEBRA"; d["pending"]["u"] = {"k": "a", "t": 9e9, "cwd": "/p", "show": "rm -rf ZEBRA"}
    json.dump(d, open(memory.path(), "w")); n = d["learned"][k]["n"]; r = memory.listing()[0]
    assert "ZEBRA" not in open(memory.path()).read() and r["n"] == n


def test_labels():
    lab = lambda c: memory.label(Action(tool="bash", command=c))
    assert lab("git push --force origin main") == "git push" and lab("cd /x && ./tools/deploy.sh secret") == "cd, deploy.sh" and lab("") == "" and all(memory.LABEL.fullmatch(lab(c)) for c in ("a b", "git -C /x/y push", "sudo rm -rf /", "x" * 90, "echo hi | tee f"))
