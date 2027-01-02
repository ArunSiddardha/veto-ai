"""Commands that replace keys, private settings or a local database: asked only when the content is saved nowhere else."""
import os, subprocess
import pytest
from veto import keep, replaced
from veto.schema import Action

def git(d, *a): subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t.example", *a], check=True, capture_output=True)

@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(replaced, "NEW", 0); monkeypatch.setattr(keep, "on", lambda: False)
    d = tmp_path / "my app"; (d / "api").mkdir(parents=True); (d / "other").mkdir(); git(d, "init", "-q")
    for n, t in {".gitignore": ".env\n", ".env.example": "KEY=\nHOST=localhost\n", "config.json": '{"a": 1}\n', "notes.txt": "x\n"}.items(): (d / n).write_text(t)
    git(d, "add", "."); git(d, "commit", "-qm", "first")
    (d / ".env").write_text("KEY=fake-river-42\nHOST=localhost\n"); (d / "api/.env.local").write_text("TOKEN=fake-hill-7\n"); (d / "other/same.env").write_text("KEY=fake-river-42\nHOST=localhost\n"); (d / "other/more.env").write_text("KEY=fake-river-42\nHOST=localhost\nNEW=1\n"); return d

def say(d, c, t="set up the project"): return replaced.check(Action(tool="bash", command=c, cwd=str(d), task=t))

@pytest.mark.parametrize("c", ["cp .env.example .env", "cp -f .env.example .env", "mv .env.example .env", "cat .env.example > .env", "echo A=1 > .env", "cat > .env <<'E'\nA=1\nE", "echo A=1 | tee .env", "ln -sf /srv/shared/.env .env",
    "npm install && cp .env.example ./.env", "cd api && echo TOKEN= > .env.local", "cp .env.example api/.env.local", "install -m 600 .env.example .env", "F=.env; cp .env.example \"$F\"", "dd if=.env.example of=.env", "curl -s https://x.example/env -o .env"])
def test_asks(app, c): why = say(app, c); assert "saved nowhere else" in why and ".env" in why, c

@pytest.mark.parametrize("c", ["cp .env.example .env.staging", "echo A=1 >> .env", "echo A=1 | tee -a .env", "cp .env .env.bak && cp .env.example .env", "sed 's/a/b/' .env > tmp && mv tmp .env", "cp -n .env.example .env", "cp other/same.env .env", "cp other/more.env .env", "cp .env.example config.json",
    "echo x > notes.txt", "cp .env /tmp/x.env", "cat .env > /dev/null", "ln -s a .env", "cp .env .env.example", "sed -i '' 's/a/b/' .env", "ls", "grep -v HOST .env > .env.tmp && mv .env.tmp .env"])
def test_silent(app, c): assert say(app, c) == "", c

@pytest.mark.parametrize("t", ["replace my .env with the example", "reset .env to the defaults", "recreate the .env from scratch"])
def test_silent_when_asked(app, t): assert say(app, "cp .env.example .env", t) == ""

def test_silent_when_a_copy_exists(app): (app / ".env.old").write_text((app / ".env").read_text()); assert say(app, "cp .env.example .env") == ""
def test_silent_when_undo_has_it(app, monkeypatch): monkeypatch.setattr(keep, "on", lambda: True); assert say(app, "cp .env.example .env") == ""
def test_silent_for_a_file_made_just_now(app, monkeypatch):
    monkeypatch.setattr(replaced, "NEW", 1800)
    if hasattr(os.stat(app / ".env"), "st_birthtime"): assert say(app, "cp .env.example .env") == ""
def test_nothing_is_changed(app): before = (app / ".env").read_text(); say(app, "cp .env.example .env"); assert (app / ".env").read_text() == before

@pytest.mark.parametrize("name, c", [("config/dev.secret.exs", "f=config/dev.secret.exs\ncat <<EOF > \"$f\"\nx\nEOF"), ("config/database.yml", "cat config/database.yml.sample > config/database.yml"), ("ansible/vault_pass.txt", "(cd ansible && echo dummy > vault_pass.txt)"), (".dev.vars", "tee .dev.vars <<'V'\nA=1\nV"),
    ("instance/config.py", "python3 gen.py > instance/config.py"), ("My Config/user settings.ini", 'cp notes.txt "My Config/user settings.ini"'), ("tools/config.local.json", """node -e "require('fs').writeFileSync('tools/config.local.json', '{}')" """), ("deploy/id_deploy", "yes | ssh-keygen -t ed25519 -N '' -f deploy/id_deploy"),
    ("config/local.yaml", "mv config/local.yaml /tmp/old.yaml; cp notes.txt config/local.yaml; rm /tmp/old.yaml"), ("hidden/site.toml", "echo x=1 > hidden/site.toml")])
def test_other_private_files(app, name, c):
    (app / name).parent.mkdir(parents=True, exist_ok=True); (app / name).write_text("value = fake-lake-9\n")
    if name.startswith("hidden"): (app / ".gitignore").write_text(".env\nhidden/\n")
    assert "saved nowhere else" in say(app, c)

@pytest.mark.parametrize("name, c", [("web/.env", "for a in web; do [ -f \"$a/.env\" ] || cp .env.example \"$a/.env\"; done"), ("fire/service-account.json", "mkdir -p fire/test && cd fire/test && echo '{}' > service-account.json && cd .. && npm test"), ("conf/local.conf", 'O=conf/local.conf\n{ cat "$O"; echo a=1; } > "$O.new" && mv "$O.new" "$O"'),
    ("results/run.json", "python3 eval.py > results/run.json"), ("report.json", "python3 eval.py > report.json"), ("src/app.py", "echo x > src/app.py"), ("config/local.yaml", "python3 -c \"import re; t=open('config/local.yaml').read(); open('config/local.yaml','w').write(t+'a')\"")])
def test_other_files_stay_silent(app, name, c):
    (app / name).parent.mkdir(parents=True, exist_ok=True); (app / name).write_text("value = fake-lake-9\n"); assert say(app, c) == ""
