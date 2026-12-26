"""
Rookery: rclone 내려받기

업로드를 쓰는 사람에게만 필요하고 30MB나 되어 배포본에 넣지 않고, 필요해졌을 때 받는다.
시험해 본 버전 하나만 받으며, 여기 적은 체크섬과 다르면 실행하지 않는다.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import platform
import shutil
import sys
import zipfile
from pathlib import Path

import httpx

from app.core.errors import describe_error
from app.core.logger import logger
from app.core.rclone import FailureKind, RcloneError
from app.core.runtime import app_dir

VERSION = "1.76.1"

#: 실행 환경별 파일 이름과 SHA-256. 버전을 올릴 때 https://downloads.rclone.org의 SHA256SUMS에서 옮겨 적는다.
_BUILDS = {
    ("win32", "amd64"): (
        "windows-amd64", "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8"
    ),
    ("win32", "arm64"): (
        "windows-arm64", "66b5f01604aa913284689a6b0c1111523c4d8317d47650232cf995a9fe50f805"
    ),
    ("linux", "x86_64"): (
        "linux-amd64", "76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31"
    ),
    ("linux", "aarch64"): (
        "linux-arm64", "3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698"
    ),
    ("darwin", "x86_64"): (
        "osx-amd64", "e87e6578a46f1f4fc6c47f06cc998b738c6ef4499ead8409f1a85fef63386213"
    ),
    ("darwin", "arm64"): (
        "osx-arm64", "f8a11796fca19cf93e8f2ea9975c63ce976b48975af3f3ccf734441479eac292"
    ),
}


async def install_rclone() -> Path:
    """rclone을 bin/ 폴더에 내려받고 그 경로를 돌려준다. 이미 있으면 바꾼다."""
    build = _BUILDS.get((sys.platform, platform.machine().lower()))
    if build is None:
        raise RcloneError(
            FailureKind.BLOCKED,
            "이 컴퓨터에 맞는 rclone은 자동으로 받을 수 없습니다. "
            "프로그램 옆 bin/ 폴더에 직접 넣어 주세요.",
        )
    name, sha256 = build
    folder = f"rclone-v{VERSION}-{name}"
    program = "rclone.exe" if sys.platform == "win32" else "rclone"
    target = app_dir() / "bin" / program

    logger.info(f"[업로드] rclone {VERSION}을 내려받습니다.")
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            response = await client.get(f"https://downloads.rclone.org/v{VERSION}/{folder}.zip")
        response.raise_for_status()
    except httpx.HTTPError as e:
        raise RcloneError(
            FailureKind.NETWORK, f"rclone을 내려받지 못했습니다. {describe_error(e)}"
        ) from e

    if hashlib.sha256(response.content).hexdigest() != sha256:
        raise RcloneError(
            FailureKind.NETWORK, "내려받은 rclone이 공식 파일과 달라 쓰지 않았습니다."
        )
    try:
        await asyncio.to_thread(_unpack, response.content, f"{folder}/{program}", target)
    except OSError as e:
        raise RcloneError(
            FailureKind.BLOCKED, f"rclone을 저장하지 못했습니다: {e.strerror or e}"
        ) from e
    logger.info(f"[업로드] rclone을 준비했습니다: {target}")
    return target


def _unpack(archive: bytes, member: str, target: Path) -> None:
    """압축에서 실행 파일 하나만 꺼낸다. 다 쓴 뒤에 이름을 바꿔 쓰다 만 파일이 실행되지 않게 한다."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{target.name}.part")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            with files.open(member) as source, part.open("wb") as copy:
                shutil.copyfileobj(source, copy)
        part.chmod(0o755)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
