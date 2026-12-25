# -*- mode: python ; coding: utf-8 -*-
# Rookery PyInstaller 빌드 스펙 (onefile 방식)
# 사용법: pyinstaller rookery.spec --clean

import re
import sys
from importlib.metadata import distribution, packages_distributions
from pathlib import Path

import certifi
from PyInstaller.utils.hooks import collect_submodules, collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

sys.path.insert(0, str(Path(SPECPATH) / "scripts"))
import third_party_licenses as licenses

# ── 파일 속성용 버전 ─────────────────────────────────────────
# backend/app/version.py 하나만 보고 읽는다. 여기에 숫자를 또 적어두면
# 릴리즈할 때마다 두 곳을 고쳐야 하고, 반드시 한쪽을 잊는다.
APP_VERSION = re.search(
    r'__version__ = "([^"]+)"',
    Path("backend/app/version.py").read_text(encoding="utf-8"),
).group(1)

# 파일 버전은 항상 4자리여야 한다 (2.0.3 -> 2, 0, 3, 0).
_VERSION_TUPLE = (tuple(int(x) for x in APP_VERSION.split(".")) + (0, 0, 0, 0))[:4]

# 우클릭 → 속성 → 자세히에서 보이는 정보. 이게 없으면 배포한 실행 파일에
# 누가 만들었는지 흔적이 남지 않는다.
VERSION_RESOURCE = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=_VERSION_TUPLE,
        prodvers=_VERSION_TUPLE,
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        # 0x0409(en-US) + 1200(Unicode). 어느 언어의 Windows에서도 이 블록을
        # 찾아 보여주므로 한국어 문자열을 담아도 문제가 없다.
        StringFileInfo([
            StringTable("040904B0", [
                StringStruct("CompanyName", "Serian"),
                StringStruct("FileDescription", "Rookery — 라이브 감시·녹화 및 아카이브 도구"),
                StringStruct("FileVersion", APP_VERSION),
                StringStruct("InternalName", "Rookery"),
                StringStruct("LegalCopyright", "Copyright (c) 2026 Serian (github.com/eruminyu). MIT License."),
                StringStruct("OriginalFilename", "Rookery.exe"),
                StringStruct("ProductName", "Rookery"),
                StringStruct("ProductVersion", APP_VERSION),
            ]),
        ]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

# ── 숨겨진 임포트 (자동 탐지가 안 되는 모듈) ─────────────────
hidden_imports = [
    *collect_submodules("uvicorn"),
    *collect_submodules("fastapi"),
    *collect_submodules("app"),
    # UI 트레이
    "pystray",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    # 비동기 / HTTP
    *collect_submodules("aiofiles"),
    "aiofiles",
    "aiofiles.os",
    "aiofiles.threadpool",
    *collect_submodules("aiohttp"),
    "aiohttp",
    "websockets",
    # FastAPI 의존
    "multipart",
    "python_multipart",
    "email.mime.text",
    "email.mime.multipart",
    # pydantic / settings
    "pydantic",
    "pydantic.v1",
    "pydantic_settings",
    "pydantic_core",
    "pydantic_core._pydantic_core",
    # chzzkpy
    "chzzkpy",
    # discord
    "discord",
    "discord.ext.commands",
    # yt-dlp
    "yt_dlp",
    *collect_submodules("yt_dlp_ejs"),
    # dotenv
    "dotenv",
    # ssl
    "certifi",
]

# ── 데이터 파일 ───────────────────────────────────────────────
datas = [
    # 빌드된 프론트엔드 정적 파일
    ("backend/app/static", "app/static"),
    # 앱 아이콘
    ("assets/icon.png", "assets"),
    # SSL 인증서 번들 (certifi)
    (certifi.where(), "certifi"),
    # 유튜브 JS 챌린지(서명·n-파라미터) 풀이 번들 스크립트 (yt-dlp-ejs)
    *collect_data_files("yt_dlp_ejs"),
]

# ── 외부 바이너리: ffmpeg는 라이선스 문제로 번들하지 않음 ──────
# 사용자가 bin/ffmpeg.exe에 넣거나 시스템 PATH에 설치해야 함.
# run.py의 _run_dependency_check()가 시작 시 자동 감지 및 안내함.
binaries = []

a = Analysis(
    ["backend/run.py"],
    pathex=["backend"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # mutagen(GPL)은 음원 파일에 태그를 쓸 때만 필요하고 이 앱은 그 기능을 쓰지 않는다.
    # 넣으면 배포본 전체가 GPL을 따라야 하고, 없으면 yt-dlp가 알아서 건너뛴다.
    excludes=["tkinter", "test", "unittest", "pytest", "setuptools", "mutagen"],
    noarchive=False,
)

# ── 함께 넣은 오픈소스의 라이선스 ─────────────────────────────
# 설치된 패키지를 전부 적으면 넣지도 않은 개발 도구가 섞인다. 실제로 들어간 모듈에서
# 거꾸로 패키지를 찾는다. PyInstaller는 exe를 여는 부분이 함께 들어가므로 따로 더한다.
_OWNERS = packages_distributions()
_BUNDLED = {re.split(r"[\\/.]", name, maxsplit=1)[0] for name, _, _ in [*a.pure, *a.binaries]}
_PACKAGES = {package for module in _BUNDLED for package in _OWNERS.get(module, [])} | {"pyinstaller"}
_LICENSES = Path(workpath) / "third-party-licenses.txt"
licenses.write(
    [
        licenses.python_itself(Path(sys.base_prefix) / "LICENSE.txt", sys.version.split()[0]),
        *licenses.python_components(distribution(name) for name in _PACKAGES),
        *licenses.web_components(Path("frontend")),
    ],
    _LICENSES,
)
a.datas.append((f"app/static/{licenses.STATIC_PATH}", str(_LICENSES), "DATA"))

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Rookery",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,           # 의존성 감지 안내 때 CMD 창이 필요하므로 True
    icon="assets/icon.ico", # Windows 아이콘
    version=VERSION_RESOURCE,
)
