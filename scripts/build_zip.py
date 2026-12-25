"""
스마트 앱 컨트롤이 켜진 윈도우 11에서도 실행되는 zip을 만든다.

스마트 앱 컨트롤은 서명도 평판도 없는 exe, dll, pyd를 막을 수 있다. PyInstaller로 만든
Rookery.exe가 바로 그런 파일이다. zip에는 파이썬 재단이 서명한 python.exe를 이름만 바꿔 넣고,
패키지도 PyPI에 올라온 그대로 넣는다. 한 바이트라도 바뀌면 서명과 평판이 사라지므로 이런 파일은
고치지 않는다.

사용법: 프론트엔드를 빌드한 뒤 저장소 루트에서
    python scripts/build_zip.py
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from importlib.metadata import distributions
from pathlib import Path

import third_party_licenses as licenses

ROOT = Path(__file__).resolve().parents[1]
PARTS = Path(__file__).resolve().parent / "zip"

#: 윈도우용으로 나온 마지막 3.13. chzzkpy가 고정한 패키지들이 3.14를 지원하지 않는다.
PYTHON = ("3.13.17", "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38")
#: 앱이 스스로 최신으로 바꾸는 파일이라, 처음 켤 때 너무 오래되지만 않으면 된다.
YTDLP = ("2026.12.12", "64dc23fcd1838b1c085d20b4e60c63add7d8847f93348f58f28dc91ddf9a07cf")

#: python.exe가 켜지면서 바로 찾는 것들이라 옆에 있어야 한다. 나머지는 app 폴더에 넣어 둔다.
_NEXT_TO_EXE = {"python313.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
_UNUSED_PYTHON = {"pythonw.exe", "python.cat", "python313._pth", "LICENSE.txt"}

_IMPORT_PATHS = r"""app\python\python313.zip
app\python
app\lib
app\backend
import site
"""


def app_version() -> str:
    text = (ROOT / "backend/app/version.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def download(url: str, sha256: str, folder: Path) -> Path:
    path = folder / url.rsplit("/", 1)[1]
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"받은 파일의 해시가 다릅니다: {url}")
    path.write_bytes(data)
    return path


def place_python(archive: Path, package: Path) -> None:
    """공식 파이썬을 풀어 놓는다. 사용자가 여는 폴더에는 꼭 필요한 파일만 보이게 한다."""
    with zipfile.ZipFile(archive) as source:
        for name in source.namelist():
            if name in _UNUSED_PYTHON:
                continue
            if name == "python.exe":
                target = package / "Rookery.exe"
            elif name in _NEXT_TO_EXE:
                target = package / name
            else:
                target = package / "app/python" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read(name))
    (package / "python313._pth").write_text(_IMPORT_PATHS, encoding="utf-8", newline="\r\n")
    shutil.copy(PARTS / "sitecustomize.py", package / "app/python")


def install_packages(target: Path) -> None:
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
            "--no-deps", "--no-compile", "--require-hashes", "--only-binary=:all:",
            "--platform", "win_amd64", "--python-version", "3.13", "--implementation", "cp",
            "--abi", "cp313", "--abi", "abi3", "--abi", "none",
            "--target", str(target), "--requirement", str(PARTS / "requirements.txt"),
        ],
        check=True,
    )
    # pip이 그 자리에서 만드는 실행 파일은 서명도 평판도 없고, 앱이 쓰지도 않는다.
    for name in ("bin", "Scripts", "share"):
        shutil.rmtree(target / name, ignore_errors=True)


def copy_app(target: Path) -> None:
    """앱 코드와 화면을 담는다. 폴더째 복사하면 개발 중 생긴 설정이나 쿠키가 섞일 수 있어 골라 담는다."""
    app = ROOT / "backend/app"
    files = [ROOT / "backend/run.py", *app.rglob("*.py")]
    files += [path for path in (app / "static").rglob("*") if path.is_file()]
    for path in files:
        copy = target / path.relative_to(ROOT)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, copy)
    (target / "assets").mkdir()
    shutil.copy(ROOT / "assets/icon.png", target / "assets")


def write_licenses(python_archive: Path, package: Path) -> None:
    text = package.parent / "LICENSE.txt"
    with zipfile.ZipFile(python_archive) as source:
        text.write_bytes(source.read("LICENSE.txt"))
    licenses.write(
        [
            licenses.python_itself(text, PYTHON[0]),
            *licenses.python_components(distributions(path=[str(package / "app/lib")])),
            *licenses.web_components(ROOT / "frontend"),
        ],
        package / "app/backend/app/static" / licenses.STATIC_PATH,
    )


def build(work: Path, output: Path) -> Path:
    package = work / "Rookery"
    version, sha256 = PYTHON
    python = download(f"https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip", sha256, work)
    place_python(python, package)
    install_packages(package / "app/lib")
    copy_app(package / "app")
    write_licenses(python, package)

    (package / "bin").mkdir()
    version, sha256 = YTDLP
    download(f"https://github.com/yt-dlp/yt-dlp/releases/download/{version}/yt-dlp", sha256, package / "bin")

    # 옛 메모장은 BOM이 없으면 한글을 깨뜨린다.
    guide = (PARTS / "readme.txt").read_text(encoding="utf-8")
    (package / "먼저 읽어주세요.txt").write_text(guide, encoding="utf-8-sig", newline="\r\n")

    output.mkdir(parents=True, exist_ok=True)
    target = output / f"Rookery-v{app_version()}-windows-x64.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(work))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="윈도우용 zip을 만든다.")
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="zip을 둘 폴더 (기본: dist)")
    output = parser.parse_args().output
    if not (ROOT / "backend/app/static/index.html").is_file():
        raise SystemExit("화면이 빌드되지 않았습니다. frontend에서 npm run build를 먼저 실행하세요.")
    with tempfile.TemporaryDirectory() as work:
        target = build(Path(work), output)
    print(f"{target} ({target.stat().st_size / 1024 / 1024:.1f}MB)")


if __name__ == "__main__":
    main()
