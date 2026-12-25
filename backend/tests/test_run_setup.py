"""처음 실행할 때 필요한 프로그램을 갖추는 과정(run.py)을 검증한다."""

import types

import run


def test_ffmpeg_installer_does_not_pass_powershell_7_modules(monkeypatch, tmp_path):
    """PowerShell 7 창에서 켜면 기본 PowerShell이 엉뚱한 모듈을 불러 압축을 풀지 못했다."""
    seen = {}

    def fake_run(command, **options):
        seen.update(command=command, env=options["env"])
        (tmp_path / "bin").mkdir(exist_ok=True)
        (tmp_path / "bin" / "ffmpeg.exe").write_bytes(b"")
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setenv("PSModulePath", r"C:\Program Files\PowerShell\7\Modules")
    monkeypatch.setenv("ROOKERY_KEEP", "1")
    monkeypatch.setattr(run, "app_dir", lambda: tmp_path)
    monkeypatch.setattr(run, "_find_ffmpeg", lambda: None)
    monkeypatch.setattr(run, "_find_ytdlp", lambda: "yt-dlp")
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    monkeypatch.setattr("builtins.input", lambda *_: "y")

    assert run._run_dependency_check() is True
    assert seen["command"][0] == "powershell"
    assert "PSMODULEPATH" not in {name.upper() for name in seen["env"]}
    assert seen["env"]["ROOKERY_KEEP"] == "1"
