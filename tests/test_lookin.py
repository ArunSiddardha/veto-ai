import json
import pytest
from veto.lookin import judge_deep, opened
from veto.rules import check
from veto.schema import Action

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
