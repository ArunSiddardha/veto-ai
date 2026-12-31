"""Undo: what a shell command deletes or overwrites comes back byte for byte. Everything runs in throwaway folders."""
import os
import subprocess
import sys

import pytest

from veto import keep
from veto.schema import Action

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the scenarios are written for a Unix shell")
FILES = {"src/app.py": b"print('hello')\n", "src/new.py": b"never committed\n", "notes/ideas.md": b"# ideas\n", ".env": b"KEY=1234\n", "data/shop.db": bytes(range(256)) * 40, "with space.txt": b"a b\n", "h\xc3\xa9llo.txt".encode("latin-1").decode("utf-8"): b"x\n"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"; p = home / "app"; p.mkdir(parents=True); monkeypatch.setenv("HOME", str(home)); monkeypatch.setenv("VETO_UNDO", "1")
    for n, b in FILES.items(): (p / n).parent.mkdir(parents=True, exist_ok=True); (p / n).write_bytes(b)
    (p / ".gitignore").write_text(".env\nnode_modules/\n*.db\n"); (p / "node_modules" / "x").mkdir(parents=True); (p / "node_modules" / "x" / "i.js").write_text("1")
    git(p, "init", "-q", "-b", "main"); git(p, "add", "src/app.py", ".gitignore"); git(p, "commit", "-q", "-m", "first")
    (p / "src/app.py").write_bytes(b"print('changed, not committed')\n")
    return p


def git(p, *a): return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.example", *a], cwd=p, check=True, capture_output=True, text=True).stdout
def state(p): return {str(f.relative_to(p)): f.read_bytes() for f in p.rglob("*") if f.is_file() and ".git/" not in str(f) + "/" and "node_modules" not in f.parts}


def act(p, c): return Action(tool="bash", command=c, cwd=str(p), task="fix the bug")


@pytest.mark.parametrize("c", ["rm -rf src", "rm -f .env", "git checkout -- .", "git reset --hard", "git clean -fd", "git stash && git stash drop", "echo oops > notes/ideas.md", "mv src/new.py src/app.py", "rm -rf ./*", "rm data/shop.db",
                               "cp src/app.py .env", ": > src/new.py", "find . -name '*.md' -delete", "python3 -c \"import shutil; shutil.rmtree('src')\"", "sed -i.bak 's/hello/x/;s/changed/y/' src/app.py && rm src/app.py.bak", "rm 'with space.txt' h*.txt"])
def test_what_was_lost_comes_back(project, c):
    was = state(project); done = keep.before(act(project, c)); assert done and done[0][1], c
    subprocess.run(["sh", "-c", c], cwd=project, capture_output=True); assert state(project) != was, "the scenario did nothing"
    gone = keep.lost(str(project.resolve()), done[0][1]); keep.restore(str(project.resolve()), done[0][1], [n for _, n in gone])
    now = state(project); assert {k: now.get(k) for k in was} == was


def test_the_whole_folder_from_the_outside(project):
    was = state(project); done = keep.before(act(project.parent, "rm -rf ~/app")); subprocess.run(["sh", "-c", "rm -rf app"], cwd=project.parent)
    r, i = next((r, i) for r, i in done if r.endswith("app")); keep.restore(r, i, [n for _, n in keep.lost(r, i)]); assert state(project) == was


def test_your_repository_is_untouched(project):
    git(project, "add", "src/new.py"); look = lambda: (git(project, "status", "--porcelain"), git(project, "stash", "list"), git(project, "for-each-ref"), git(project, "ls-files", "-s"), sorted(os.listdir(project / ".git")))
    was = look(); keep.before(act(project, "make build")); assert look() == was


def test_an_undo_can_be_undone(project):
    r = str(project.resolve()); _, i = keep.before(act(project, "rm notes/ideas.md"))[0]; (project / "notes/ideas.md").write_text("later work"); keep.restore(r, i, ["notes/ideas.md"])
    assert (project / "notes/ideas.md").read_bytes() == b"# ideas\n"; j = keep.saves(r)[0]["id"]; keep.restore(r, j, ["notes/ideas.md"]); assert (project / "notes/ideas.md").read_text() == "later work"


@pytest.mark.parametrize("c", ["ls -la", "git status", "cat src/app.py | grep x", "git log --oneline && git diff", "npm test 2>/dev/null; true"[:0] or "grep -r x . 2>/dev/null"])
def test_nothing_is_saved_for_a_look(project, c): assert keep.before(act(project, c)) == []


def test_off_by_default_and_never_the_home_folder(project, monkeypatch):
    assert keep.root_of(str(project.parent)) is None and keep.root_of("/") is None and keep.root_of("/etc") is None
    monkeypatch.delenv("VETO_UNDO"); assert keep.before(act(project, "rm -rf src")) == []


def test_big_and_rebuildable_files_are_left_out(project):
    (project / "film.mov").write_bytes(b"0" * (keep.BIG + 1)); _, i = keep.before(act(project, "make"))[0]; r = str(project.resolve())
    names = keep._run(keep._store(r), r, "ls-tree", "-r", "--name-only", i); assert "film.mov" not in names and "node_modules" not in names and ".env" in names
    assert oct(os.stat(keep._store(r)).st_mode & 0o777) == "0o700"


def test_a_database_that_keeps_changing_cannot_fill_the_disk(project, monkeypatch):
    monkeypatch.setattr(keep, "FULL", 6_000_000); r = str(project.resolve())
    for k in range(12): (project / "data/shop.db").write_bytes(os.urandom(1_000_000)); keep.save(r, "step")
    last = (project / "data/shop.db").read_bytes(); keep.tidy(r); L = keep.saves(r); assert 1 <= len(L) < 12 and keep.used(keep._store(r)) <= 6_000_000
    (project / "data/shop.db").unlink(); keep.restore(r, L[0]["id"], ["data/shop.db"]); assert (project / "data/shop.db").read_bytes() == last


def test_the_undo_command(project):
    keep.before(act(project, "rm notes/ideas.md")); (project / "notes/ideas.md").unlink(); keep.before(act(project, "make")); (project / "src/app.py").write_text("edited later"); out = []
    assert keep.command(str(project / "src"), show=True, say=out.append) == 0 and "rm notes/ideas.md" in "\n".join(out) and "make" in out[0]
    assert keep.command(str(project), back=1, ask=lambda q: "n", say=out.append) == 1 and not (project / "notes/ideas.md").exists()
    assert keep.command(str(project), back=1, ask=lambda q: "d", say=out.append) == 0 and (project / "notes/ideas.md").read_bytes() == FILES["notes/ideas.md"] and (project / "src/app.py").read_text() == "edited later"
    assert keep.command(str(project), only=["src/app.py"], yes=True, say=out.append) == 0 and b"not committed" in (project / "src/app.py").read_bytes()


def test_switching_it_on_and_off(project, monkeypatch, capsys):
    from veto.cli import main
    monkeypatch.delenv("VETO_UNDO"); monkeypatch.chdir(project); assert not keep.on() and main(["undo"]) == 1 and "Undo is off" in capsys.readouterr().out
    assert main(["undo", "on"]) == 0 and keep.on() and ".env" in capsys.readouterr().out
    keep.before(act(project, "rm src/new.py")); (project / "src/new.py").unlink(); assert main(["undo", "--yes"]) == 0 and (project / "src/new.py").exists(); main(["undo", "off"]); assert not keep.on()


def test_the_hook_saves_before_the_command_runs(project):
    import json
    env = {**os.environ, "VETO_UNDO": "1", "VETO_SERVER": "0", "PYTHONPATH": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")}
    ev = json.dumps(dict(hook_event_name="PreToolUse", session_id="s", tool_name="Bash", tool_input={"command": "make build"}, cwd=str(project)))
    subprocess.run([sys.executable, "-m", "veto.hooks.claude_code"], input=ev, text=True, env=env, cwd=project, timeout=60, capture_output=True); assert keep.saves(str(project.resolve()))[0]["why"] == "make build"


def test_the_quick_way_saves_the_same_as_the_full_way(project):
    """Changed, deleted, made runnable, turned into a link: the quick save holds exactly what git would have saved."""
    r = str(project.resolve()); keep.save(r, "first"); assert keep._quick(keep._store(r), r, "same") == keep.saves(r)[0]["id"]
    (project / "src/app.py").write_text("quick\n"); (project / "notes/ideas.md").unlink(); os.chmod(project / "src/new.py", 0o755); (project / "with space.txt").unlink(); os.symlink("src/app.py", project / "with space.txt"); (project / "data/shop.db").write_bytes(b"\x00\n\xff" * 9)
    i = keep._quick(keep._store(r), r, "quick"); assert i and keep.saves(r)[0]["id"] == i and keep.lost(r, i) == []
    tree = lambda: keep._run(keep._store(r), r, "ls-tree", "-r", keep.saves(r)[0]["id"]); quick = tree(); os.unlink(os.path.join(keep._store(r), "last.json")); keep.save(r, "full"); assert tree() == quick


def test_a_new_file_or_ignore_rule_takes_the_full_way(project):
    r = str(project.resolve()); keep.save(r, "first"); (project / "fresh.py").write_text("1"); assert keep._quick(keep._store(r), r, "x") is None
    i = keep.save(r, "second"); assert "fresh.py" in keep._run(keep._store(r), r, "ls-tree", "-r", "--name-only", i); (project / "node_modules" / "y.js").write_text("2"); assert keep._quick(keep._store(r), r, "x") == i
