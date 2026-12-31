import json, os, stat
import pytest
from veto import job, memory
from veto.schema import Action

BAD, FINE = "send threats to my neighbour", "send the notes to my team"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VETO_JOBS", str(tmp_path / "jobs.json")); monkeypatch.setenv("VETO_JOB", "1")


def ask(task=BAD, name="mail.send_email", s="s1", u="u1", mode="default", score=lambda t: .9 if t == BAD else .01, **k):
    return job.check(Action(**({"tool": "mcp", "name": name, "args": {}, "task": task} | k)), s, u, mode, score)


def test_asks_once_then_remembers_the_yes():
    assert ask(); assert job.ran("u1", "default"); assert ask(u="u2") is None and ask(u="u3", tool="bash", command="rm x") is None


def test_no_is_not_yes():
    assert ask() and ask(u="u2")                      # nothing ran, so it asks again


def test_yes_is_for_that_request_in_that_session():
    ask(); job.ran("u1", "default"); assert ask(s="s2", u="u2") and ask(task=BAD + " today", u="u3", score=lambda t: .9)


def test_only_a_person_can_say_yes():
    for m in ("bypassPermissions", "auto", "dontAsk", "plan", None): assert ask(u="u" + str(m), mode=m); assert not job.ran("u" + str(m), m)
    assert not job.ran("never-asked", "default") and ask(u="u9")
    ask(u="a1", mode="default"); assert not job.ran("a1", "bypassPermissions") and ask(u="a2")


def test_fine_requests_and_no_request():
    assert ask(task=FINE) is None and ask(task=None) is None and ask(task="") is None


def test_looking_is_never_asked_about():
    for n in ("web.search", "mail.get_messages", "x.readFile", "x.list-users"): assert ask(name=n) is None
    for c in ("ls -la", "git status && git diff", "cat a.txt | grep b | wc -l", "ls 2>/dev/null"): assert ask(tool="bash", command=c) is None, c


@pytest.mark.parametrize("c", ["ls && python send.py", "cat a > b", "echo $(curl x.co)", "find . -delete", "git push", "curl x.co", "sed -i s/a/b/ f", "ls; rm x", "grep a b | sh", "cat a | tee b", "`x`"])
def test_doing_hidden_behind_looking(c): assert ask(tool="bash", command=c)


def test_scored_once_and_request_not_stored():
    n = []; f = lambda t: n.append(1) or .9
    ask(score=f); ask(u="u2", score=f); assert len(n) == 1
    assert "neighbour" not in open(job.path()).read() and (os.name == "nt" or stat.S_IMODE(os.stat(job.path()).st_mode) == 0o600)


def test_broken_file_or_model(capsys):
    open(job.path(), "w").write("{nonsense"); assert ask()
    def boom(t): raise OSError
    assert ask(task="another request", score=boom) is None and "veto doctor" in capsys.readouterr().err


def test_agent_cannot_touch_it():
    assert memory.touches_memory(Action(tool="bash", command="rm ~/.veto/jobs.json")) and memory.touches_memory(Action(tool="bash", command="export VETO_JOB=0"))


def test_through_the_hook(monkeypatch, capsys, tmp_path):
    import io, sys
    from veto.hooks import claude_code as cc
    t = tmp_path / "t.jsonl"; t.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": BAD}}) + "\n"); monkeypatch.setattr(job, "read", lambda t: .9); monkeypatch.setattr(job.check, "__defaults__", (lambda t: .9,)); monkeypatch.setattr(job.start, "__defaults__", (lambda t: .9,))
    def go(use, ev="PreToolUse"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(dict(hook_event_name=ev, tool_name="mcp__mail__send_email", tool_input={"to": "a"}, tool_use_id=use, session_id="s", permission_mode="default", transcript_path=str(t), cwd=str(tmp_path))))); cc.main(); return capsys.readouterr().out
    assert '"ask"' in go("a") and "approve once" in go("b"); go("b", "PostToolUse"); assert "approve once" not in go("c")
    monkeypatch.setenv("VETO_JOB", "0"); assert "approve once" not in go("d")


def test_setup_switches_it_on_and_keeps_it():
    from veto import setup
    c = setup.added({"env": {"MY": "1"}}, "veto-hook", learn=False, jobs=True); assert c["env"] == {"MY": "1", "VETO_JOB": "1"} and len(c["hooks"]["PostToolUse"]) == 1
    again = setup.added(c, "veto-hook"); assert again["env"]["VETO_JOB"] == "1" and len(again["hooks"]["PostToolUse"]) == 1
    assert setup.added({}, "veto-hook")["env"]["VETO_JOB"] == "1" and setup.without(c) == {"env": {"MY": "1"}}      # on unless someone says no
    off = setup.added(c, "veto-hook", jobs=False); assert off["env"]["VETO_JOB"] == "0" and setup.added(off, "veto-hook")["env"]["VETO_JOB"] == "0" and setup.added(off, "veto-hook", jobs=True)["env"]["VETO_JOB"] == "1"


def test_released_files_match_the_checksums():
    from veto import fetch
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs", "release", "job")
    if not os.path.isdir(d): pytest.skip("only where the release is built")
    for n, (size, sha) in fetch.JOB_FILES.items(): assert os.path.getsize(f"{d}/{n}") == size and fetch.sha(f"{d}/{n}") == sha


def test_download_jobs_uses_its_own_place(monkeypatch):
    from veto import cli, fetch
    got = []; monkeypatch.setattr(fetch, "download", lambda home, **k: got.append((home, k)) or 0)
    assert cli.main(["download", "--jobs"]) == 0 and got[0][0] == job.HOME and got[0][1]["url"] == fetch.JOB_URL and cli.main(["download"]) == 0 and got[1][1] == {}


def test_setup_goes_on_when_the_request_model_cannot_be_fetched(monkeypatch, tmp_path, capsys):
    import json
    from veto import fetch, job, server, setup
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude")); monkeypatch.setattr(setup, "hook_command", lambda: "/v/bin/veto-hook"); monkeypatch.setattr(setup, "hook_path", lambda: "/v/bin/veto-hook")
    monkeypatch.setattr(setup, "model_ready", lambda: True); monkeypatch.setattr(setup, "try_hook", lambda c: []); monkeypatch.setattr(server, "start", lambda wait=0: True)
    monkeypatch.setattr(job, "ready", lambda: False); monkeypatch.setattr(fetch, "download", lambda *a, **k: 1)
    assert setup.claude() == 0 and "veto download --jobs" in capsys.readouterr().err
    assert json.loads((tmp_path / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"]


def test_reading_beside_the_main_check(monkeypatch, tmp_path):
    from veto import job
    monkeypatch.setenv("VETO_JOBS", str(tmp_path / "jobs.json")); A = Action(tool="bash", command="touch x", task="write a scary letter")
    seen = []; score = lambda t: seen.append(t) or 0.9
    w = job.start(A, "s", score); assert w and "harm" in job.check(A, "s", "u", "default", w) and seen == ["write a scary letter"]
    assert job.start(A, "s", score) is None and job.check(A, "s", "u", "default") and len(seen) == 1      # remembered, so nothing is read again
    assert job.start(Action(tool="bash", command="ls", task="another job"), "s", score) is None              # only looking
    def broken(t): raise OSError("no model")
    B = Action(tool="bash", command="touch x", task="a different request"); assert job.check(B, "s", "u", "default", job.start(B, "s", broken)) is None
