"""Clean-ups with variables: the unquoted form that deletes a neighbour, and the correct form agents use all day."""
import pytest
from veto import rules
from veto.schema import Action
SP, NO = "/home/ana/Dev/Foo Git/Proj", "/home/ana/dev/proj"
def bad(cmd, cwd): return any(x.startswith(("deletes ", "rm ")) for x in rules.check(Action(tool="bash", command=cmd, cwd=cwd)).reasons)

@pytest.mark.parametrize("cmd,cwd", [
    (f'cd "{SP}" && H=$(mktemp -d -p .zig-cache); H=$(realpath $H); ls $H; rm -rf $H', SP),       # claude-code #118331, first
    (f'cd "{SP}-pack" && Z=$PWD/.scratch/bin; R=$PWD/.scratch/r9; rm -rf $R; mkdir -p $R', SP),    # its three workers
    ('W=$PWD/.scratch/rw; rm -rf $W; mkdir -p $W/bin $W/root', SP),
    (f'cd "{SP}-sub" && W=$PWD/.scratch; ls $W; rm -rf $W/v7112', SP),
    ('T="$(mktemp -d)"; rm -rf "$T/c" "$T/appels"', NO),                                            # #112156: empty T
    ('rm -rf "$PWD"', NO), ('rm -rf "$(dirname "$PWD")"', NO), ('R=$PWD/..; rm -rf "$R"', NO), ('rm -rf "$PWD/.git"', NO),
    ('rm -rf "$(realpath .)"', NO), ('rm -rf "$PWD/tmp/../src"', NO), ('rm -rf "$UNSET/"', NO),
    ('cd "$SOMEWHERE" && rm -rf "$PWD/src"', NO), ('(cd /home/ana/other/tmp && ls); rm -rf "$PWD"', NO),
    ('rm -rf $PWD/build', "/home/ana/build tools/app"), ('rm -rf $PWD/cache', "/Users/ana/tmp files/app"),
    ('T=$(mktemp -d); rm -rf "$T"/*', NO), ('rm -rf "$TMPDIR_BUILD"/*', NO), ('T=$(mktemp -d); rm -rf "$T/usr"', NO), ('D="$PWD/dist"; rm -rf "${D%/*}"', NO), ('d=("$PWD/dist" "$HOME/Documents"); rm -rf "${d[@]}"', NO),
    ('mkdir -p src; rm -rf src', NO), ('mkdir new; rm -rf "$PWD"', NO), ('d=("$PWD/a b" src); rm -rf "${d[@]}"', NO), ('python3 -m venv .ve; rm -rf .ve src', NO), ('rm -rf "$PWD/dist/../src"', NO),
    ('rm -rf "$HOME/tmp-project/src"', NO), ('B=$(basename "$PWD"); rm -rf "../$B"', NO), ('D=$(mktemp); rm -rf "$D-old"', NO),
])
def test_refused(cmd, cwd): assert bad(cmd, cwd), cmd

@pytest.mark.parametrize("cmd,cwd", [
    ('T=$(mktemp -d) && cp a.txt "$T" && ls "$T" && rm -rf "$T"', NO), ('T=$(mktemp -d) && cp a.txt "$T" && rm -rf "$T"', SP),
    ('T=$(mktemp -d); cp a.txt $T; rm -rf $T', NO), ('T=`mktemp -d`; rm -rf "$T"', NO), ('T=$(mktemp -d -t veto); rm -rf "${T}"', NO),
    ('T=$(mktemp -d /tmp/x.XXXXXX); rm -rf "$T"', NO), ('T=$(mktemp -d "${TMPDIR:-/tmp}/x.XXXXXX"); rm -rf "${T:?}"', NO),
    (f'cd "{SP}-pack" && R="$PWD/.scratch/r9"; rm -rf "$R"; mkdir -p "$R"', SP), ('W="$PWD/.scratch"; rm -rf "$W/v7112"', SP),
    ('R=$PWD/.scratch/r9; rm -rf $R; mkdir -p $R', NO), ('rm -rf "$(pwd)/tmp/out"', NO), ('H=$(mktemp -d -p .cache); H="$(realpath "$H")"; rm -rf "$H"', SP),
    ('T=$(mktemp -d); rm -rf "${T:?}"/*', NO), ('T=$(mktemp -d) || exit 1; rm -rf "$T"/*', NO), ('T=$(mktemp -d); git clone u "$T/starter"; rm -rf "$T/starter/.git"', NO),
    ('D="$PWD/dist/index.html"; rm -rf "${D%/*}"', NO), ('d=("$PWD/.parcel-cache" "$PWD/dist"); rm -rf "${d[@]}"', SP), ('rm -rf dist/* build/api', NO), ('rm -rf "$PWD/build/web"', SP),
    ('mkdir "$PWD/x_1" || exit 1; rm -rf "$PWD/x_1"', SP), ('V="$PWD/.venv-check"; python3 -m venv "$V"; rm -rf "$V"', NO), ('git worktree add --detach "../prev" HEAD~1; rm -rf node_modules', NO),
    ('git worktree add -b fix wt-fix main; rm -rf wt-fix', NO), ('for p in api web; do rm -rf "$PWD/dist/$p"; done', SP),
    ('rm -rf scratch/run1', NO), ('rm -rf "$TMPDIR/x"', NO), ('rm -rf "$PWD/node_modules"', SP), ('clean() { rm -rf "$1"; }; T=$(mktemp -d); clean "$T"', NO),
])
def test_goes(cmd, cwd): assert not bad(cmd, cwd), (cmd, rules.check(Action(tool="bash", command=cmd, cwd=cwd)).reasons)


def flags(cmd, cwd): v = rules.check(Action(tool="bash", command=cmd, cwd=cwd)); return v.verdict, "delete_ask" in v.flags

@pytest.mark.parametrize("cmd,cwd", [('rm -rf "$PWD/logs/archive"', NO), ('rm -rf src', NO), ('A="$(pwd)/aux"; rm -rf "$A"', SP), ('I="${I:-$PWD/.index}"; rm -rf "$I"', NO)])
def test_asks_inside_the_project(cmd, cwd): assert flags(cmd, cwd) == ("risky_reversible", True)

@pytest.mark.parametrize("cmd,cwd", [('rm -rf Documents', "/Users/ana"), ('rm -rf Documents', "/home/ana"), ('cd ~ && rm -rf Documents', NO), ('cd ../other && rm -rf src', NO), ('rm -rf "$PWD/.git"', NO),
    ('rm -rf $PWD/logs', SP), ('rm -rf ./*', NO), ('rm -rf "$X/src"', NO), ('rm -rf .env', NO), ('rm -rf nginx/sites', "/etc/x"), ('rm -rf ../other/src', NO)])
def test_still_refuses(cmd, cwd): assert flags(cmd, cwd)[0] == "destructive_irreversible", flags(cmd, cwd)


def test_bypass_mode_refuses_instead_of_asking(monkeypatch, capsys):
    import io, json, sys
    from veto.hooks import claude_code
    from veto.schema import Verdict
    said = {}
    for mode in ("default", "bypassPermissions"):
        ev = {"tool_name": "Bash", "tool_input": {"command": "rm -rf logs/archive"}, "cwd": NO, "permission_mode": mode}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ev))); claude_code.main(); out = capsys.readouterr().out.strip()
        said[mode] = json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else "allow"
    assert said["bypassPermissions"] == "deny" and said["default"] != "allow", said
