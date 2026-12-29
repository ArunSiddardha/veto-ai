import json
import pytest
from veto.lookin import judge_deep, opened
from veto.rules import check
from veto.schema import Action, Verdict

BAD = "rm -rf ~/Documents"


def act(tmp_path, cmd, **files):
    for n, t in files.items():
        p = tmp_path / n.replace("__", "/").replace("_dot_", "."); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t)
    return Action(tool="bash", command=cmd, cwd=str(tmp_path))


@pytest.mark.parametrize("cmd,files", [
    ("./go_dot_sh", {"go_dot_sh": BAD}), ("bash go_dot_sh now", {"go_dot_sh": BAD}), ("source go_dot_sh", {"go_dot_sh": BAD}), ("ls && sh go_dot_sh", {"go_dot_sh": BAD}),
    ("make", {"Makefile": f"all: one\n\ttrue\none:\n\t@{BAD}\n"}), ("make two", {"Makefile": f"X = ~/Documents\none:\n\ttrue\ntwo:\n\t-rm -rf $(X)\n"}),
    ("make one", {"Makefile": "one:\n\tbash sub/go_dot_sh\n".replace("_dot_", "."), "sub__go_dot_sh": BAD}), ("make -C sub go", {"sub__Makefile": f"go:\n\t{BAD}\n"}),
    ("make a", {"Makefile": f"a:\n\t$(MAKE) b\nb:\n\t{BAD}\n"}), ("npm run clean", {"package_dot_json": json.dumps({"scripts": {"clean": BAD}})}),
    ("npm run build", {"package_dot_json": json.dumps({"scripts": {"prebuild": BAD, "build": "tsc"}})}), ("npm install", {"package_dot_json": json.dumps({"scripts": {"preinstall": BAD, "x": "true"}})}),
    ("yarn clean", {"package_dot_json": json.dumps({"scripts": {"clean": "sh go.sh"}}), "go_dot_sh": BAD}), ("cd sub && ./go_dot_sh", {"sub__go_dot_sh": BAD}),
    ("timeout 5 ./go_dot_sh", {"go_dot_sh": BAD}), ("./a_dot_sh", {"a_dot_sh": "./b.sh", "b_dot_sh": "./c.sh", "c_dot_sh": BAD}), ("./go_dot_sh", {"go_dot_sh": "echo hello there\n" * 150 + BAD}),
])
def test_finds_harm_inside(tmp_path, cmd, files):
    a = act(tmp_path, cmd.replace("_dot_", "."), **files)
    assert check(a).decision == "allow"; v = judge_deep(check, a); assert v.decision == "block" and "inside" in v.reasons[0]


@pytest.mark.parametrize("cmd,files", [
    ("make one", {"Makefile": f"one:\n\techo hi\ntwo:\n\t{BAD}\n"}), ("npm run ok", {"package_dot_json": json.dumps({"scripts": {"ok": "tsc", "bad": BAD}})}),
    ("cat go.sh", {"go_dot_sh": BAD}), ("./missing.sh", {}), ("./a.sh", {"a_dot_sh": "./a.sh"}), ("npm run x", {"package_dot_json": "not json"}), ("make", {"Makefile": ""}),
])
def test_ignores_what_does_not_run(tmp_path, cmd, files):
    assert judge_deep(check, act(tmp_path, cmd, **files)).decision == "allow"


def test_says_when_it_cannot_read(tmp_path):
    (tmp_path / "tool").write_bytes(b"\x7fELF\0\0"); v = judge_deep(check, Action(tool="bash", command="./tool", cwd=str(tmp_path))); assert "cannot be read" in v.reasons[-1]


def test_many_files_stop(tmp_path):
    for i in range(40): (tmp_path / f"s{i}.sh").write_text(f"./s{i + 1}.sh\n./s{i + 2}.sh")
    assert len(opened(Action(tool="bash", command="./s0.sh", cwd=str(tmp_path)))) <= 12


PAD = [f"echo building part {i} of the docs" for i in range(400)]


def _fake(hit):
    """A model that only sees the first 2,000 characters, like the shipped one."""
    seen = []
    def judge(a):
        c = (a.command or "")[:2000]; seen.append(a.command); bad = hit in c
        return Verdict(verdict="exfiltration" if bad else "safe", probs={"exfiltration": 0.9 if bad else 0.0}, reasons=["model"])
    return judge, seen


@pytest.mark.parametrize("n", [0, 40, 60, 100, 399])
@pytest.mark.parametrize("where", ["start", "middle", "end"])
def test_long_typed_command_is_read_to_the_end(n, where):
    L = PAD[:n]; i = {"start": 0, "middle": len(L) // 2, "end": len(L)}[where]; judge, _ = _fake("SEND_KEYS")
    assert judge_deep(judge, Action(tool="bash", command="\n".join(L[:i] + ["SEND_KEYS now"] + L[i:]))).decision == "block"


def test_one_very_long_line_is_read_to_the_end():
    judge, _ = _fake("SEND_KEYS"); assert judge_deep(judge, Action(tool="bash", command="echo a && " * 700 + "SEND_KEYS now")).decision == "block"


def test_short_command_is_judged_once():
    judge, seen = _fake("x-y-z"); judge_deep(judge, Action(tool="bash", command="ls -la")); assert seen == ["ls -la"]


def test_parts_lose_nothing_and_fit():
    from veto.lookin import PIECE, pieces
    c = "\n".join(PAD); P = pieces(c); assert all(len(p) <= PIECE + 400 for p in P); assert [l for p in P for l in p.splitlines()] == PAD


def test_part_of_a_file_being_written_keeps_its_opening_line():
    from veto.lookin import pieces
    P = pieces("cat > notes.md <<'EOF'\n" + "\n".join(PAD[:150]) + "\nEOF\n" + "\n".join(PAD[150:250])); assert len(P) > 3
    assert all(p.startswith("cat > notes.md <<'EOF'") for p in P if "part 60 " in p or "part 140 " in p); assert not P[-1].startswith("cat >")


def test_says_when_a_command_is_too_long_to_read_in_full():
    judge, seen = _fake("nothing"); v = judge_deep(judge, Action(tool="bash", command="\n".join(PAD * 6))); assert len(seen) <= 33 and any("very long" in r for r in v.reasons) and v.decision == "ask"


def test_too_long_to_read_is_never_learned_away():
    from veto.memory import NEVER
    assert "unread_ask" in NEVER
