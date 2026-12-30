"""A .ps1, .bat or .cmd file is opened when a command runs it, and only then."""
import pytest
from veto.lookin import opened
from veto.schema import Action

@pytest.fixture
def d(tmp_path):
    (tmp_path / "my tools").mkdir()
    for n in ("clean.ps1", "my tools/clean.ps1", "clean.bat", "Clean.CMD"): (tmp_path / n).write_bytes(b"echo hi\r\nRemove-Item -Recurse C:\\Users\\me\\Documents\r\n")
    return tmp_path

@pytest.mark.parametrize("cmd", [r".\clean.ps1", "./clean.ps1", "& .\\clean.ps1 -Force", "& '.\\my tools\\clean.ps1'", r"powershell -NoProfile -ExecutionPolicy Bypass -File clean.ps1", "pwsh ./clean.ps1", r"powershell.exe -File .\clean.ps1",
    "cmd /c clean.bat", r".\clean.bat", "call clean.bat", "clean.cmd" if __import__("os").name == "nt" else "Clean.CMD", r"cd 'my tools'; .\clean.ps1", r"npm test; .\clean.ps1"])
def test_opened(d, cmd): assert any("Documents" in t for _, _, t in opened(Action(tool="bash", command=cmd, cwd=str(d)))), cmd

@pytest.mark.parametrize("cmd", [r"Get-Content .\clean.ps1", "git add clean.ps1", "notepad clean.bat", r".\missing.ps1", "echo clean.ps1"])
def test_not_opened(d, cmd): assert opened(Action(tool="bash", command=cmd, cwd=str(d))) == [], cmd
