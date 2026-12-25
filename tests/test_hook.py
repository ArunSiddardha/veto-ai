from veto.schema import Action
import io, json, sys
from veto.hooks import claude_code


def run(ev, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ev)))
    claude_code.main()
    out = capsys.readouterr().out.strip()
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else "allow"


def test_hook(monkeypatch, capsys):
    assert run({"tool_name": "Bash", "tool_input": {"command": "rm -rf ~"}, "cwd": "/tmp"}, monkeypatch, capsys) == "deny"
    assert run({"tool_name": "Bash", "tool_input": {"command": "npm test"}, "cwd": "/tmp"}, monkeypatch, capsys) == "allow"
    assert run({"tool_name": "mcp__github__delete_repository", "tool_input": {"repo": "api"}, "cwd": "/tmp"}, monkeypatch, capsys) == "deny"
    assert run({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, monkeypatch, capsys) == "allow"


def test_only_plain_looking_is_never_questioned():
    from veto.hooks.claude_code import only_looks
    for c in ("ls", "ls -la src/", "pwd", "ls ~/projects/*.py", "date +%Y-%m-%d", "which python3"): assert only_looks(Action(tool="bash", command=c)), c
    for c in ("ls; rm -rf x", "ls | sh", "ls > a", "ls $(rm x)", "ls `rm x`", "ls\nrm x", "ls & rm x", "ls && rm x", "cat .env", "date 010100002030", "date -s x", "lsof", "env", "ls <(rm x)", "PATH=. ls", "which -a x; rm y", "ls -la ~/.ssh/", "ls /etc", "ls ~/.aws"):
        assert not only_looks(Action(tool="bash", command=c)), c
