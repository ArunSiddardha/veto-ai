"""Each event below follows the shape in that tool's official hook docs (read 25 Dec 2026)."""
import io, json, sys
import pytest
from veto.hooks import agents

BAD, OK = "rm -rf ~", "npm test"


def go(agent, ev, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(ev if isinstance(ev, str) else json.dumps(ev)))
    assert agents.run(agent) == 0
    out = capsys.readouterr().out.strip()
    return json.loads(out) if out else None


@pytest.mark.parametrize("cmd,want", [(BAD, "deny"), (OK, "allow")])
def test_shell_everywhere(cmd, want, monkeypatch, capsys):
    monkeypatch.setattr("veto.server.ask", lambda a, **k: None)
    r = go("codex", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/tmp"}, monkeypatch, capsys)
    assert (r["hookSpecificOutput"]["permissionDecision"] if r else "allow") == want
    r = go("gemini", {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command", "tool_input": {"command": cmd}, "cwd": "/tmp"}, monkeypatch, capsys)
    assert (r["decision"] if r else "allow") == want
    r = go("cursor", {"hook_event_name": "beforeShellExecution", "command": cmd, "cwd": "/tmp", "sandbox": False}, monkeypatch, capsys)
    assert r["permission"] == want
    for args in ({"command": cmd}, json.dumps({"command": cmd})):
        r = go("copilot", {"sessionId": "s", "timestamp": 1, "cwd": "/tmp", "toolName": "bash", "toolArgs": args}, monkeypatch, capsys)
        assert (r["permissionDecision"] if r else "allow") == want


def test_mcp(monkeypatch, capsys):
    monkeypatch.setattr("veto.server.ask", lambda a, **k: None)
    assert go("codex", {"tool_name": "mcp__github__delete_repository", "tool_input": {"repo": "api"}}, monkeypatch, capsys)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert go("gemini", {"tool_name": "mcp_github_delete_repository", "tool_input": {"repo": "api"}}, monkeypatch, capsys)["decision"] == "deny"
    assert go("cursor", {"hook_event_name": "beforeMCPExecution", "tool_name": "delete_repository", "tool_input": "{\"repo\": \"api\"}", "mcp_server_name": "github"}, monkeypatch, capsys)["permission"] == "deny"


def test_question_when_the_tool_cannot_ask(monkeypatch, capsys):
    monkeypatch.setattr(agents, "judge", lambda e: ("ask", "Veto: risky"))
    c = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "x"}}
    monkeypatch.delenv("VETO_ASK", raising=False)
    r = go("codex", c, monkeypatch, capsys)["hookSpecificOutput"]
    assert r["permissionDecision"] == "deny" and "person's decision" in r["permissionDecisionReason"]
    assert go("gemini", c, monkeypatch, capsys)["decision"] == "deny"
    assert go("cursor", {"hook_event_name": "preToolUse", "tool_name": "Write", "tool_input": {}}, monkeypatch, capsys)["permission"] == "deny"
    assert go("cursor", {"hook_event_name": "beforeShellExecution", "command": "x"}, monkeypatch, capsys)["permission"] == "ask"
    assert go("copilot", {"toolName": "bash", "toolArgs": {"command": "x"}}, monkeypatch, capsys)["permissionDecision"] == "ask"
    monkeypatch.setenv("VETO_ASK", "warn")
    assert go("codex", c, monkeypatch, capsys) == {"systemMessage": "Veto: risky"}


def test_patch_is_split_by_file():
    p = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-x\n+y\n*** Delete File: old notes.txt\n*** Add File: b.py\n+z\n*** End Patch"
    e = agents.events("codex", {"tool_name": "apply_patch", "tool_input": {"command": p}, "cwd": "/w"})
    assert [(x["tool_name"], x["tool_input"].get("file_path") or x["tool_input"].get("command")) for x in e] == [("Edit", "src/a.py"), ("Bash", "rm 'old notes.txt'"), ("Edit", "b.py")]
    assert "+y" in e[0]["tool_input"]["new_string"] and "+z" not in e[0]["tool_input"]["new_string"]


def test_file_tools_and_reads():
    ev = lambda n, a: agents.events("gemini", {"tool_name": n, "tool_input": a})
    assert ev("write_file", {"file_path": "a", "content": "b"})[0]["tool_input"] == {"file_path": "a", "content": "b"}
    assert ev("replace", {"file_path": "a", "new_string": "b"})[0]["tool_name"] == "Edit"
    assert ev("read_file", {"file_path": "a"}) == []


def test_bad_input_and_learning_flag(monkeypatch, capsys):
    monkeypatch.setenv("VETO_LEARN", "1"); monkeypatch.setattr("veto.server.ask", lambda a, **k: None)
    assert go("codex", "not json", monkeypatch, capsys) is None
    assert go("cursor", "[]", monkeypatch, capsys) == {"permission": "allow"}
    go("codex", {"tool_name": "Bash", "tool_input": {"command": OK}}, monkeypatch, capsys)
    import os; assert os.environ["VETO_LEARN"] == "1"


def test_setup_prints_valid_settings():
    for a in agents.AGENTS:
        t = agents.setup(a); assert f"veto-hook {a}" in t.replace(".EXE", "").replace(".exe", ""); json.loads(t[t.index("{"):t.rindex("}") + 1])
