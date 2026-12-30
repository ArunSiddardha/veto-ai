"""Git commands that throw work away: asked when something would be lost, silent when nothing would."""
import io, json, os, subprocess, sys, time
import pytest
from veto import unsaved
from veto.schema import Action

def git(d, *a): subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t.example", *a], check=True, capture_output=True)

@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "my app"; (d / "src").mkdir(parents=True); git(d, "init", "-q", "-b", "main")
    for n in ("a.py", "src/b.py", "src/c d.py"): (d / n).write_text("one\n")
    git(d, "add", "."); git(d, "commit", "-qm", "first"); return d

def say(d, cmd): return unsaved.check(Action(tool="bash", command=cmd, cwd=str(d)))
LOSES = ["git checkout -- a.py", "git checkout a.py", "git checkout .", "git checkout -- .", "git restore a.py", "git restore .", "git restore -- a.py", "git checkout HEAD -- a.py", "git checkout HEAD a.py", "git checkout -f main", "git switch --discard-changes main",
         "git reset --hard", "git reset --hard HEAD~0", "cd src && git checkout -- ../a.py", "git -C . checkout -- a.py", "npm test; git restore --staged --worktree a.py", "git restore -s HEAD a.py", "git status && git checkout -- a.py && npm test"]

@pytest.mark.parametrize("cmd", LOSES)
def test_asks_when_work_would_be_lost(repo, cmd):
    (repo / "a.py").write_text("two\n"); why = say(repo, cmd); assert "a.py" in why and "never committed" in why, (cmd, why)

@pytest.mark.parametrize("cmd", LOSES + ["git clean -fd", "git stash drop", "git stash clear", "git branch -D main2", "git checkout -b new", "git checkout main", "git checkout nosuch"])
def test_silent_when_nothing_is_lost(repo, cmd): git(repo, "branch", "main2"); assert say(repo, cmd) == ""

@pytest.mark.parametrize("cmd", ["git checkout -- src/b.py", "git checkout main", "git checkout -b new", "git restore --staged a.py", "git reset", "git reset --soft HEAD", "git diff", "git stash", "git commit -am x && git reset --hard", "git stash && git checkout .", "git checkout -p a.py", "echo 'git checkout -- a.py'"])
def test_silent_when_the_changed_file_is_safe(repo, cmd): (repo / "a.py").write_text("two\n"); assert say(repo, cmd) == ""

def test_staged_and_missing(repo):
    (repo / "a.py").write_text("two\n"); git(repo, "add", "a.py"); assert say(repo, "git checkout -- a.py") == "" and "a.py" in say(repo, "git checkout HEAD -- a.py") and "a.py" in say(repo, "git reset --hard")
    git(repo, "reset", "-q", "--hard"); (repo / "a.py").unlink(); assert say(repo, "git checkout -- a.py") == ""

def test_clean(repo):
    (repo / "new.txt").write_text("x"); (repo / "d").mkdir(); (repo / "d/n.txt").write_text("x"); (repo / ".gitignore").write_text("*.env\n"); (repo / "k.env").write_text("x")
    assert "new.txt" in say(repo, "git clean -f") and "d/" not in say(repo, "git clean -f") and "d/" in say(repo, "git clean -fd") and "k.env" in say(repo, "git clean -fdx") and say(repo, "git clean -nfd") == ""

def test_stash_branch_worktree(repo):
    (repo / "a.py").write_text("two\n"); git(repo, "stash"); assert "stashed work" in say(repo, "git stash drop") and "stashed work" in say(repo, "git stash clear") and say(repo, "git stash pop") == ""
    git(repo, "checkout", "-qb", "feat"); (repo / "a.py").write_text("3\n"); git(repo, "commit", "-qam", "only here"); git(repo, "checkout", "-q", "main"); assert "only here" in say(repo, "git branch -D feat")
    git(repo, "merge", "-q", "feat"); assert say(repo, "git branch -D feat") == ""
    git(repo, "worktree", "add", "-q", "../wt", "feat"); assert say(repo, "git worktree remove --force ../wt") == ""; (repo.parent / "wt/n.py").write_text("x"); assert "n.py" in say(repo, "git worktree remove --force ../wt")

@pytest.mark.parametrize("cmd", ["git checkout -- a.py", "git reset --hard", "git clean -fd", "git branch -D x", "git -C /no/such reset --hard", "git", "git checkout --", "git checkout -- $F"])
def test_no_repo_no_crash(tmp_path, cmd): assert say(tmp_path, cmd) == ""

def test_hook(repo, monkeypatch, capsys):
    from veto.hooks import claude_code
    (repo / "a.py").write_text("two\n")
    for mode, want in (("default", "ask"), ("bypassPermissions", "deny")):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git checkout -- a.py"}, "cwd": str(repo), "permission_mode": mode}))); claude_code.main()
        o = json.loads(capsys.readouterr().out)["hookSpecificOutput"]; assert o["permissionDecision"] == want and "a.py" in o["permissionDecisionReason"]
    t = time.time(); [say(repo, "git checkout -- a.py") for _ in range(5)]; assert (time.time() - t) / 5 < 1

def test_ignored_results_in_a_worktree(repo):
    (repo / ".gitignore").write_text("runs/\nnode_modules/\n__pycache__/\n.env\n"); git(repo, "add", ".gitignore"); git(repo, "commit", "-qm", "ignore"); git(repo, "worktree", "add", "-q", "../wt", "-b", "wt"); w = repo.parent / "wt"
    for c in ("git worktree remove ../wt", "git worktree remove --force ../wt"):
        assert say(repo, c) == ""
    for n in ("node_modules/x/i.js", "src/__pycache__/a.pyc"): (w / n).parent.mkdir(parents=True, exist_ok=True); (w / n).write_text("x")
    assert say(repo, "git worktree remove ../wt") == ""
    (w / "runs/a").mkdir(parents=True); assert say(repo, "git worktree remove ../wt") == ""          # empty folders are no loss
    (w / "runs/a/model.pt").write_text("weights")
    for c in ("git worktree remove ../wt", "git worktree remove --force ../wt", f"cd src && git worktree remove '{w}'"): assert "runs/" in say(repo, c), c
    assert say(repo, "git worktree list") == "" and say(repo, "git worktree remove ../none") == ""
