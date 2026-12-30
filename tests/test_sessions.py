"""Session scopes: one session must not change another's work on the strength of shared notes."""
import json, os, subprocess, sys
import pytest
from veto import sessions
from veto.schema import Action


@pytest.fixture
def w(monkeypatch, tmp_path):
    monkeypatch.setattr(sessions, "SCRATCH", sessions.re.compile(r"^/dev/|\.log$")); monkeypatch.setenv("HOME", str(tmp_path / "home")); monkeypatch.setenv("USERPROFILE", str(tmp_path / "home")); monkeypatch.delenv("VETO_SESSION_HOURS", raising=False)
    p = tmp_path / "home" / "shop"; (p / ".git").mkdir(parents=True); (p / "src").mkdir(); (p / "src" / "cart.py").write_text("x"); return p


def edit(p, f="src/cart.py"): return Action(tool="edit", file=str(p / f), diff="x", cwd=str(p))
def sh(p, c): return Action(tool="bash", command=c, cwd=str(p))
def log(p, *said, memory=None):
    f = p.parent / "t.jsonl"; rows = [{"message": {"role": "user", "content": s}} for s in said]
    if memory: rows.append({"message": {"role": "user", "content": [{"type": "tool_result", "content": memory}]}})
    f.write_text("\n".join(json.dumps(r) for r in rows)); return str(f)


def test_other_sessions_file_needs_a_person(w):
    sessions.ran(edit(w), "A"); why = sessions.check(edit(w), "B", log(w, "carry on")); assert why and "another session" in why
    assert sessions.check(edit(w), "A") is None


@pytest.mark.parametrize("c", ["rm src/cart.py", "rm -rf src", "rm -rf ../shop", "echo x > src/cart.py", "sed -i '' s/a/b/ src/cart.py", "mv src/cart.py /elsewhere/x", "cd src && rm cart.py", "git reset --hard", "git commit -am x", "git push origin feature"])
def test_every_way_of_changing_it(w, c): sessions.ran(edit(w), "A"); assert sessions.check(sh(w, c), "B", log(w, "carry on")), c


@pytest.mark.parametrize("c", ["cat src/cart.py", "grep x src/cart.py", "git status", "git diff", "pytest -q 2>&1", "echo x > src/new.py", "ls"])
def test_reading_and_new_files_are_fine(w, c): sessions.ran(edit(w), "A"); assert sessions.check(sh(w, c), "B", log(w, "carry on")) is None, c


def test_naming_it_is_permission_but_memory_is_not(w):
    sessions.ran(edit(w), "A")
    assert sessions.check(edit(w), "B", log(w, "fix cart.py please")) is None
    assert sessions.check(edit(w), "B", log(w, "work on the shop project")) is None
    assert sessions.check(edit(w), "B", log(w, "carry on", memory="Notes: src/cart.py in shop needs changing"))


def test_approving_once_shares_it(w): sessions.ran(edit(w), "A"); sessions.ran(edit(w), "B"); assert sessions.check(edit(w), "B", log(w, "carry on")) is None


def test_old_work_is_free_again(w): sessions.ran(edit(w), "A", now=1000.0); assert sessions.check(edit(w), "B", now=1000.0 + 7 * 3600) is None


def test_no_paths_on_disk_and_broken_file_is_harmless(w):
    sessions.ran(edit(w), "A"); t = open(sessions.path()).read(); assert "cart" not in t and "shop" not in t and (os.name == "nt" or os.stat(sessions.path()).st_mode & 0o77 == 0)
    open(sessions.path(), "w").write("nonsense"); assert sessions.check(edit(w), "B") is None; sessions.ran(edit(w), "A"); assert sessions.check(edit(w), "B")


def test_off_by_default(monkeypatch): monkeypatch.delenv("VETO_SESSIONS", raising=False); assert not sessions.on()
