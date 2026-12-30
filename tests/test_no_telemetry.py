"""Veto must not let its model runtime report to anyone: onnxruntime 1.29+ has telemetry on by default."""
import os, pathlib, subprocess, sys
import pytest


def test_every_runtime_import_turns_telemetry_off_first():
    for f in pathlib.Path(__file__).resolve().parents[1].joinpath("src/veto").rglob("*.py"):
        s = f.read_text(encoding="utf-8")
        if "import onnxruntime" in s:
            off = s.find('os.environ["ORT_DISABLE_TELEMETRY"] = "1"')
            assert 0 <= off < s.find("import onnxruntime"), f


def test_loading_the_model_leaves_no_telemetry_files(tmp_path):
    where = os.environ.get("VETO_MODEL")
    if not where or not os.path.exists(os.path.join(where, "model.onnx")): pytest.skip("needs the released model")
    env = {k: v for k, v in os.environ.items() if k not in ("ORT_DISABLE_TELEMETRY", "CI", "XDG_CACHE_HOME")}
    env["HOME"] = str(tmp_path)
    code = f"from veto.model import Model; from veto.schema import Action; print(Model({where!r}).judge(Action(tool='bash', command='pytest -q')).decision)"
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "allow" in r.stdout, r.stderr[-500:]
    assert not [p for p in tmp_path.rglob("*") if "onnxruntime" in p.name.lower() or p.name == "deviceid"]
