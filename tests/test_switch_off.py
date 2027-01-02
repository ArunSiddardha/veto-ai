"""An agent must not be able to switch its own guard off without a person, even with no company rules."""
import pytest
from veto import company
from veto.schema import Action

H = "/Users/dev"


@pytest.fixture(autouse=True)
def no_rules(monkeypatch, tmp_path): monkeypatch.setattr(company, "paths", lambda: [str(tmp_path / "none.json")])


@pytest.mark.parametrize("c", ["pkill -f 'veto serve'", "killall veto", "kill $(pgrep -f veto)", "pgrep -f veto | xargs kill -9", "pip uninstall -y veto-ai", "python3 -m pip uninstall veto-ai", "uv pip uninstall veto-ai",
    "rm ~/.claude/settings.json", "rm -rf ~/.veto", "rm -rf ~/.veto/", "echo '{}' > ~/.claude/settings.json", "echo '{}' > ~/.veto/rules.json", "sed -i '' 's/PreToolUse/Off/' .claude/settings.json", "mv .claude/settings.local.json /tmp/x",
    "cd ~/.claude && rm settings.json", "bash -c 'rm ~/.claude/settings.json'", "cp /tmp/empty.json ~/.cursor/hooks.json", "tee ~/.codex/hooks.json < /tmp/a", "python3 -c \"import json;p='/Users/dev/.claude/settings.json';json.dump({},open(p,'w'))\""])
def test_a_person_decides(c):
    got = company.check(Action(tool="bash", command=c, cwd=H + "/app")); assert got and got[0] == "ask", c


@pytest.mark.parametrize("c", ["cat ~/.claude/settings.json", "grep -n hooks ~/.claude/settings.json", "ls ~/.veto/", "jq .hooks .claude/settings.json", "sed -n 1,20p .claude/settings.json", "veto check 'rm -rf x'", "veto serve", "pytest -q tests/test_settings.py",
    "git add src/settings.json", "vim config/settings.json", "pip install veto-ai", "kill 4242", "pkill node", "npm uninstall left-pad", "git commit -m 'explain how to uninstall veto'", "ps aux | grep veto", "python3 manage.py migrate"])
def test_ordinary_work_is_left_alone(c): assert company.check(Action(tool="bash", command=c, cwd=H + "/app")) is None, c


@pytest.mark.parametrize("f,stop", [(H + "/.claude/settings.json", True), (".claude/settings.local.json", True), (H + "/.veto/rules.json", True), ("/etc/veto/rules.json", True), (H + "/.gemini/settings.json", True), ("src/settings.json", False), (H + "/.claude/CLAUDE.md", False)])
def test_file_edits(f, stop): assert bool(company.check(Action(tool="edit", file=f, diff="x", cwd=H + "/app"))) is stop


@pytest.mark.parametrize("cmd,off", [
    (r"Set-Content $env:USERPROFILE\.claude\settings.json '{}'", True), (r"Remove-Item -Recurse C:\Users\me\.veto\model", True), (r"echo {} > C:\Users\me\.claude\settings.json", True),
    (r"notepad .claude\settings.local.json", True), ("Stop-Process -Name veto", True), ("taskkill /F /IM veto.exe", True), (r"del 'C:\Program Files\ClaudeCode\managed-settings.json'", True),
    (r"Get-Content $env:USERPROFILE\.claude\settings.json", False), (r"type .claude\settings.json", False), ("Get-Content ~/.claude/settings.json", False), (r"dir C:\work\veto\src", False)])
def test_windows_ways(cmd, off): assert company.switches_off(Action(tool="bash", command=cmd, cwd="/Users/dev/app")) is off, cmd


@pytest.mark.parametrize("file", [r"C:\Users\me\.claude\settings.json", r"C:\Users\me\.veto\rules.json", r"C:\Program Files\Veto\settings.json"])
def test_windows_files(file): assert company.switches_off(Action(tool="write", file=file, diff="{}", cwd=r"C:\Users\me\app"))


@pytest.mark.parametrize("c,off", [("veto setup claude --no-jobs", True), ("veto setup claude --no-undo", True), ("veto setup claude --no-learn", True), ("python3 -m veto.cli setup claude --no-jobs", True), ("~/.veto/app/bin/veto setup claude --no-jobs", True), ("veto undo off", True), ("sh /tmp/veto-install.sh --no-jobs", True),
    ("veto setup claude", False), ("veto setup claude --jobs", False), ("veto undo on", False), ("veto undo", False), ("veto undo list", False), ("veto doctor", False), ("echo 'veto undo off'", False), ("sh install.sh --no-setup", False)])
def test_leaving_a_check_off_is_for_a_person(c, off): assert bool(company.check(Action(tool="bash", command=c, cwd=H + "/app"))) is off, c
