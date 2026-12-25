import json, os, subprocess
import pytest
from veto import company
from veto.schema import Action
from test_hook import run

RULES = [{"name": "main", "do": "block", "push_to": ["main", "release/*"]}, {"name": "infra", "do": "block", "command": ["terraform destroy", "kubectl delete"]},
         {"name": "prod", "do": "ask", "mentions": ["prod-db"]}, {"name": "billing", "do": "block", "files": ["src/billing/*"]}, {"name": "refund", "do": "block", "tool": ["stripe.*refund*"]}]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "r.json").write_text(json.dumps({"rules": RULES})); monkeypatch.setattr(company, "paths", lambda: [str(tmp_path / "r.json")])
    w = tmp_path / "w"; w.mkdir(); subprocess.run(["git", "init", "-q", "-b", "feature", str(w)], check=True)
    return w


def d(cmd, w, **k):
    r = company.check(Action(tool="bash", command=cmd, cwd=str(w), **k)); return r[0] if r else "allow"


@pytest.mark.parametrize("cmd", ["git push origin main", "git push -f origin HEAD:main", "git push origin +feature:refs/heads/main", "git push origin release/2.1", "git push --all", "git push --mirror origin",
    "git push origin --delete main", "git push origin :main", "bash -c 'git push origin main'", "B=main; git push origin $B", "g'i't push origin ma\"i\"n", "sudo git -c a=b push -o ci.skip origin main", "git push origin $UNKNOWN",
    "npm test && git push origin main", "terraform -chdir=live destroy -auto-approve", "kubectl -n shop delete deploy api", "rm src/billing/tax.py", "echo x > src/billing/a.py", "cd src && rm billing/tax.py", "rm -rf src/billing", "cat /etc/veto/rules.json", "echo '{}' > ~/.veto/rules.json"])
def test_blocked(cmd, repo): assert d(cmd, repo) == "block"


@pytest.mark.parametrize("cmd", ["git push origin feature", "git push", "git push origin main:feature", "git pull origin main", "git checkout main", "echo git push origin main", "terraform plan", "kubectl get pods", "cat src/billings.py", "git commit -m 'push to main'", "psql reprod-dbx"])
def test_allowed(cmd, repo): assert d(cmd, repo) == "allow"


def test_bare_push_uses_the_branch_you_are_on(repo):
    subprocess.run(["git", "-C", str(repo), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    assert d("git push", repo) == "block" and d("git push origin HEAD", repo) == "block" and d(f"cd / && git -C {repo} push", repo) == "block"
    assert d("git push origin feature", repo) == "allow"


def test_inside_a_script_and_ask(repo):
    (repo / "go.sh").write_text("#!/bin/sh\ngit push origin main\n"); (repo / "q.py").write_text("connect('prod-db')\n")
    assert d("./go.sh", repo) == "block" and d("psql -h prod-db -c 'select 1'", repo) == "ask" and d("python q.py", repo) == "ask"
    assert d("psql -h prod-db && git push origin main", repo) == "block"


def test_files_and_tools(repo):
    assert company.check(Action(tool="edit", file=str(repo / "src/billing/tax.py"), diff="x"))[0] == "block"
    assert company.check(Action(tool="edit", file=str(repo / "src/cart.py"), diff="x")) is None
    assert company.check(Action(tool="mcp", name="stripe.create_refund", args={}))[0] == "block" and company.check(Action(tool="mcp", name="stripe.list_charges", args={})) is None


def test_a_broken_file_is_never_ignored(tmp_path, monkeypatch):
    p = tmp_path / "r.json"; monkeypatch.setattr(company, "paths", lambda: [str(p)])
    for t in ("{", '{"rules": [{"do": "blok", "command": "x"}]}', '{"rules": [{"do": "block", "comand": "x"}]}', "[]"):
        p.write_text(t); assert company.check(Action(tool="bash", command="ls"))[0] == "ask", t


def test_no_file_no_effect(monkeypatch):
    monkeypatch.setattr(company, "paths", lambda: []); assert company.check(Action(tool="bash", command="git push origin main")) is None


def test_hook_and_learning_cannot_relax(repo, monkeypatch, capsys):
    from veto import memory, personal, tune
    monkeypatch.setenv("VETO_LEARN", "1"); monkeypatch.setattr("veto.server.ask", lambda a, **k: {"verdict": "safe", "rec": [[0]], "own": {}})
    for m in (personal, tune): monkeypatch.setattr(m, "relaxes", lambda *a: True); monkeypatch.setattr(m, "seen", lambda *a: None)
    monkeypatch.setattr(memory, "remembered", lambda *a: True)
    ev = lambda c: {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": str(repo)}
    assert run(ev("git push origin main"), monkeypatch, capsys) == "deny" and run(ev("psql -h prod-db -c 'select 1'"), monkeypatch, capsys) == "ask" and run(ev("ls"), monkeypatch, capsys) == "allow"
