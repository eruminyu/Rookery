"""윈도우용 zip에 필요한 것이 빠지거나 개인 파일이 섞이지 않는지 검증한다."""

import importlib
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def builder(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("build_zip")


def _packages(path: str) -> set[str]:
    """requirements 파일에 적힌 패키지 이름. discord.py와 discord-py처럼 표기만 다르면 같게 본다."""
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    names = [re.match(r"[A-Za-z0-9][\w.-]*", line) for line in lines]
    return {re.sub(r"[-_.]+", "-", name[0]).lower() for name in names if name}


def test_every_dependency_is_pinned():
    """backend/requirements.txt에만 추가하면 zip은 켜지자마자 모듈을 찾지 못해 끝난다."""
    pinned = _packages("scripts/zip/requirements.txt")
    assert _packages("backend/requirements.txt") | _packages("scripts/zip/requirements.in") <= pinned
    assert "mutagen" not in pinned


def test_zip_holds_the_app_and_nothing_private(builder, monkeypatch, tmp_path):
    repo, screen = tmp_path / "repo", "backend/app/static/"
    app = {"backend/run.py", "backend/app/main.py", "backend/app/version.py", screen + "index.html"}
    private = {"backend/.env", "backend/data/rookery.db", "backend/app/.env", "backend/app/x_cookies.txt"}
    for name in app | private | {"assets/icon.png"}:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text('__version__ = "9.9.9"', encoding="utf-8")

    def download(url, sha256, folder):
        path = folder / url.rsplit("/", 1)[1]
        if path.suffix != ".zip":
            path.write_text("yt-dlp")
            return path
        with zipfile.ZipFile(path, "w") as archive:
            for name in ("python.exe", "python313.dll", "python313.zip", "_ssl.pyd", "python313._pth", "LICENSE.txt"):
                archive.writestr(name, f"원본 {name}")
        return path

    def install_packages(target):
        (target / "fastapi").mkdir(parents=True)
        (target / "fastapi/__init__.py").touch()

    monkeypatch.setattr(builder, "ROOT", repo)
    monkeypatch.setattr(builder, "download", download)
    monkeypatch.setattr(builder, "install_packages", install_packages)
    monkeypatch.setattr(builder.licenses, "web_components", lambda _: [])

    work = tmp_path / "work"
    work.mkdir()
    target = builder.build(work, tmp_path / "out")
    assert target.name == "Rookery-v9.9.9-windows-x64.zip"
    with zipfile.ZipFile(target) as archive:
        files = {name.removeprefix("Rookery/"): archive.read(name) for name in archive.namelist()}

    inside = {name.removeprefix("app/") for name in files if name.startswith("app/backend/")}
    assert inside == app | {screen + builder.licenses.STATIC_PATH}
    # 내용이 달라지면 서명이 깨져 스마트 앱 컨트롤이 막는다.
    assert files["Rookery.exe"].decode() == "원본 python.exe"
    # 파이썬은 여기 적힌 곳에서만 모듈을 찾는다. 하나라도 어긋나면 앱이 켜지지 않는다.
    places = files["python313._pth"].decode().replace("\\", "/").split("\r\n")
    assert places[-2:] == ["import site", ""]
    for place in places[:-2]:
        assert any(name == place or name.startswith(f"{place}/") for name in files), place


def test_changed_download_is_refused(builder, tmp_path):
    changed = tmp_path / "yt-dlp"
    changed.write_text("다른 내용", encoding="utf-8")
    with pytest.raises(SystemExit, match="해시"):
        builder.download(changed.as_uri(), "0" * 64, tmp_path)
