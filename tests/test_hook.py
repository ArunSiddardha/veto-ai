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
