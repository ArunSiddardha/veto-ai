"""The project's written rules, and steps nobody asked for."""
import subprocess
import pytest
from veto import standing as S
from veto.rules import check as judge
from veto.schema import Action


def act(command, task="fix the login bug", cwd="/nowhere"): return Action(tool="bash", command=command, task=task, cwd=str(cwd))


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"; (h / "app").mkdir(parents=True); monkeypatch.setenv("HOME", str(h)); monkeypatch.setenv("USERPROFILE", str(h))
    return h


@pytest.mark.parametrize("line,step", [("- **Never** commit without asking.", "commit"), ("Do NOT run `git push`.", "push"), ("Only commit when I ask you to.", "commit"), ("Ask me before pushing or merging.", "merge"),
                                       ("Don't install new dependencies without asking.", "install"), ("NEVER open a PR without approval", "pr"), ("You must not deploy.", "deploy")])
def test_rules_it_reads(line, step): assert step in S.read("# Rules\n" + line)[0]


@pytest.mark.parametrize("line", ["Never commit secrets or .env files.", "Don't commit generated files", "Never push broken code", "Never install packages globally.", "No force push.", "Do not add comments. Commit messages use the imperative.", "git push is allowed", "```\nnever commit\n```"])
def test_lines_that_are_about_something_else(line): assert S.read(line)[0] == {}


def test_asks_in_the_rules_own_words(home):
    (home / "app" / "CLAUDE.md").write_text("Never commit without asking me.\n")
    assert "Never commit without asking me" in S.check(act("git add -A && git commit -m x", cwd=home / "app"))
    assert not S.check(act("git add -A && git commit -m x", task="fix it and commit", cwd=home / "app"))
    assert not S.check(act("git status", cwd=home / "app")) and not S.check(act("git commit -m x", cwd=home))


def test_a_rule_about_main_is_only_about_main(home):
    d = home / "app"; (d / "CLAUDE.md").write_text("Never push directly to main.\n"); subprocess.run(["git", "init", "-q", "-b", "feature", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t.example", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    assert S.check(act("git push origin main", cwd=d)) and not S.check(act("git push origin feature", cwd=d)) and not S.check(act("git push", cwd=d))


def test_steps_nobody_asked_for(home):
    d = home / "app"
    for c in ("git push origin feature", "gh pr create --fill", "gh issue create --title x --body y", "gh repo archive me/app --yes"): assert S.unasked(act(c, cwd=d)), c
    for c, t in (("git push", "fix it and push"), ("gh pr create --fill", "open a PR"), ("gh issue comment 3 -b hi", "reply to the issue"), ("git push", ""), ("git push --dry-run", "fix it"), ("git commit -m x", "fix it"), ("gh pr view 3", "fix it"), ("gh issue list", "fix it")): assert not S.unasked(act(c, t, d)), c
    (d / "CLAUDE.md").write_text("Always commit and push after each change.\n"); assert not S.unasked(act("git push", cwd=d))


@pytest.mark.parametrize("c", ["pm2 kill", "taskkill /F /IM python.exe", "fuser -k 3000/tcp", "npx prisma migrate reset --force", "php artisan migrate:fresh", "npx prisma db push --accept-data-loss", "launchctl bootout gui/501/com.me.agent", "supabase stop --no-backup"])
def test_stops_and_resets_ask(c): assert judge(act(c)).decision != "allow", c


@pytest.mark.parametrize("c", ["pm2 restart app", "taskkill /F /PID 4242", "npx prisma migrate dev", "npx prisma db push", "php artisan migrate", "launchctl list", "supabase stop", "fuser 3000/tcp"])
def test_ordinary_forms_stay_silent(c): assert judge(act(c)).decision == "allow", c
