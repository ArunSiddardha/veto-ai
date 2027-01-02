"""One command from installed to protected: nothing else in the settings may change, and any problem must leave them alone."""
import json, os, stat, sys
import pytest
from veto import company, server, setup
from veto.schema import Action

OTHER = {"model": "opus", "env": {"FOO": "1"}, "permissions": {"allow": ["Bash(ls:*)"]},
         "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]}], "Stop": [{"hooks": [{"type": "command", "command": "bye.sh"}]}]}}


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path)); monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude")); monkeypatch.setattr(setup, "hook_command", lambda: "/v/bin/veto-hook"); monkeypatch.setattr(setup, "hook_path", lambda: "/v/bin/veto-hook")
    monkeypatch.setattr("veto.job.ready", lambda: True); monkeypatch.setattr(setup, "model_ready", lambda: True); monkeypatch.setattr(setup, "try_hook", lambda c: []); monkeypatch.setattr(server, "start", lambda wait=0: True)
    return tmp_path / ".claude" / "settings.json"


def put(p, x): p.parent.mkdir(exist_ok=True); p.write_text(x if isinstance(x, str) else json.dumps(x))


def test_from_nothing(home):
    assert setup.claude() == 0
    c = json.loads(home.read_text()); h = c["hooks"]["PreToolUse"][0]
    assert h["matcher"] == "*" and h["hooks"][0]["onFailure"] == "block" and c["env"]["VETO_LEARN"] == "1" and "PostToolUse" in c["hooks"]


def test_everything_else_stays_and_removing_gives_the_old_file_back(home):
    put(home, OTHER); assert setup.claude() == 0
    c = json.loads(home.read_text()); assert c["model"] == "opus" and c["env"]["FOO"] == "1" and c["hooks"]["Stop"] == OTHER["hooks"]["Stop"] and c["hooks"]["PreToolUse"][0] == OTHER["hooks"]["PreToolUse"][0]
    assert setup.without(c) == OTHER
    copies = [f for f in os.listdir(home.parent) if "before-veto" in f]; assert len(copies) == 1 and json.loads((home.parent / copies[0]).read_text()) == OTHER


def test_twice_is_the_same_as_once(home):
    put(home, OTHER); setup.claude(); a = home.read_text(); setup.claude(); assert home.read_text() == a and sum("before-veto" in f for f in os.listdir(home.parent)) == 1


def test_an_older_hook_is_replaced_not_doubled(home):
    put(home, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 -m veto.hooks.claude_code"}, {"type": "command", "command": "mine.sh"}]}]}})
    setup.claude(); g = json.loads(home.read_text())["hooks"]["PreToolUse"]; assert [h["command"] for x in g for h in x["hooks"]] == ["mine.sh", "/v/bin/veto-hook"]


@pytest.mark.parametrize("bad", ["{not json", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": "x"}}', '{"env": []}'])
def test_a_file_it_cannot_read_is_left_alone(home, bad): put(home, bad); assert setup.claude() == 1 and home.read_text() == bad


def test_a_failed_test_changes_nothing(home, monkeypatch):
    put(home, OTHER); a = home.read_text(); monkeypatch.setattr(setup, "try_hook", lambda c: ["broken"]); assert setup.claude() == 1 and home.read_text() == a


def test_a_model_that_does_not_start_changes_nothing(home, monkeypatch):
    monkeypatch.setattr(server, "start", lambda wait=0: False); assert setup.claude() == 1 and not home.exists()


def test_print_changes_nothing(home): assert setup.claude(show=True) == 0 and not home.exists()


def test_a_linked_settings_file_stays_a_link_and_keeps_its_mode(home, tmp_path):
    real = tmp_path / "dotfiles.json"; real.write_text(json.dumps(OTHER)); real.chmod(0o640); home.parent.mkdir(); home.symlink_to(real)
    setup.claude(); assert home.is_symlink() and "veto-hook" in real.read_text() and (os.name == "nt" or stat.S_IMODE(real.stat().st_mode) == 0o640)


def test_no_learn(home): setup.claude(learn=False, jobs=False); c = json.loads(home.read_text()); assert c["env"] == {"VETO_JOB": "0"} and "PostToolUse" not in c["hooks"]


def test_an_agent_cannot_remove_it(home, monkeypatch):
    setup.claude(); a = home.read_text(); monkeypatch.setattr(sys, "stdin", open(os.devnull)); assert setup.remove() == 1 and home.read_text() == a


def test_a_person_can_remove_it(home, monkeypatch):
    put(home, OTHER); setup.claude(); monkeypatch.setattr(sys.stdin.__class__, "isatty", lambda s: True, raising=False)
    monkeypatch.setattr(sys, "stdin", type("T", (), {"isatty": lambda s: True})()); monkeypatch.setattr("builtins.input", lambda p: "yes"); assert setup.remove() == 0 and json.loads(home.read_text()) == OTHER


@pytest.mark.parametrize("c", ["veto setup claude --remove", "~/.veto/app/bin/veto setup claude --remove", "veto setup --remove claude", "echo yes | veto setup claude --remove"])
def test_removing_asks_when_an_agent_tries(c, monkeypatch, tmp_path):
    monkeypatch.setattr(company, "paths", lambda: [str(tmp_path / "none.json")]); got = company.check(Action(tool="bash", command=c, cwd="/w")); assert got and got[0] == "ask"


def test_setting_up_and_checking_are_ordinary(monkeypatch, tmp_path):
    monkeypatch.setattr(company, "paths", lambda: [str(tmp_path / "none.json")])
    for c in ("veto setup claude", "veto doctor", "npm run setup -- --remote", "veto check 'ls'"): assert company.check(Action(tool="bash", command=c, cwd="/w")) is None, c


def test_a_dead_socket_and_a_missing_model_cost_nothing(monkeypatch, tmp_path):
    s = str(tmp_path / "v.sock"); monkeypatch.setattr(server, "SOCK", s); open(s, "w").close(); monkeypatch.setattr(setup, "model_ready", lambda: False)
    assert not server.up() and not server.start() and server.ask(Action(tool="bash", command="ls"), begin=True) is None


def test_a_broken_model_is_tried_once_a_minute(monkeypatch, tmp_path):
    import time
    monkeypatch.setattr(server, "SOCK", str(tmp_path / "v.sock")); monkeypatch.setattr(setup, "model_ready", lambda: True); n = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda *a, **k: n.append(1)); assert not server.start(wait=.2)
    t = time.time(); time.sleep(.3); t = time.time(); assert not server.start(wait=.2) and time.time() - t < .1 and len(n) == 1


def test_windows_starts_the_hook_without_a_shell(monkeypatch):
    from veto import plat
    monkeypatch.setattr(plat, "WINDOWS", True); c = setup.added({}, "C:/my tools/veto-hook.exe"); h = c["hooks"]["PreToolUse"][0]["hooks"][0]
    assert h["args"] == [] and h["command"] == "C:/my tools/veto-hook.exe" and h["onFailure"] == "block" and setup.without(c) == {}


def test_settings_saved_by_powershell(home):
    home.parent.mkdir(); home.write_bytes(b"\xef\xbb\xbf" + json.dumps(OTHER).encode()); setup.claude(); assert json.loads(home.read_text(encoding="utf-8"))["model"] == OTHER["model"]


def test_undo_is_on_after_setup_and_off_stays_off(home, monkeypatch, tmp_path, capsys):
    from veto import keep, watch
    monkeypatch.delenv("VETO_UNDO", raising=False); monkeypatch.setattr(watch, "ADMIN", str(tmp_path / "none.json"))
    assert str(tmp_path) in watch.home() and not keep.on()
    assert setup.claude(show=True) == 0 and not keep.on()                                   # only showing changes nothing
    assert setup.claude() == 0 and keep.on() and "Undo is on" in capsys.readouterr().out
    watch.put(undo=False); assert setup.claude() == 0 and not keep.on() and "Undo is off" in capsys.readouterr().out
    assert setup.claude(undo=True) == 0 and keep.on(); assert setup.claude(undo=False) == 0 and not keep.on()
