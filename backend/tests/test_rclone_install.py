"""rclone을 내려받는 과정을 확인한다. 받은 프로그램은 그대로 실행되므로 공식 파일이 아니면 버려야 한다."""

from __future__ import annotations

import hashlib
import io
import os
import platform
import sys
import zipfile

import httpx
import pytest

from app.core import rclone_install
from app.core.rclone import FailureKind, RcloneError
from app.core.rclone_install import VERSION, install_rclone

PROGRAM = "rclone.exe" if sys.platform == "win32" else "rclone"


def archive(content: bytes = b"new program") -> bytes:
    folder, data = f"rclone-v{VERSION}-test", io.BytesIO()
    with zipfile.ZipFile(data, "w") as files:
        files.writestr(f"{folder}/README.txt", "읽어 주세요")
        files.writestr(f"{folder}/{PROGRAM}", content)
    return data.getvalue()


@pytest.fixture
def bin_dir(tmp_path, monkeypatch):
    """오래된 rclone이 들어 있는 bin/ 폴더."""
    monkeypatch.setattr(rclone_install, "app_dir", lambda: tmp_path)
    monkeypatch.setattr(rclone_install, "_BUILDS", {
        (sys.platform, platform.machine().lower()): ("test", hashlib.sha256(archive()).hexdigest())
    })
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / PROGRAM).write_bytes(b"old program")
    return folder


@pytest.fixture
def answer(monkeypatch):
    """내려받는 서버가 돌려줄 답을 정한다."""
    asked: list[str] = []

    def serve(response: httpx.Response | Exception) -> list[str]:
        def handle(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            if isinstance(response, Exception):
                raise response
            return response

        client = httpx.AsyncClient
        monkeypatch.setattr(
            "app.core.rclone_install.httpx.AsyncClient",
            lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
        )
        return asked

    return serve


def contents(folder) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


@pytest.mark.asyncio
async def test_replaces_the_program(bin_dir, answer):
    asked = answer(httpx.Response(200, content=archive()))
    assert await install_rclone() == bin_dir / PROGRAM
    assert asked == [f"https://downloads.rclone.org/v{VERSION}/rclone-v{VERSION}-test.zip"]
    assert contents(bin_dir) == {PROGRAM: b"new program"}
    assert os.access(bin_dir / PROGRAM, os.X_OK)


@pytest.mark.asyncio
async def test_creates_the_folder(bin_dir, answer):
    (bin_dir / PROGRAM).unlink()
    bin_dir.rmdir()
    answer(httpx.Response(200, content=archive()))
    await install_rclone()
    assert contents(bin_dir) == {PROGRAM: b"new program"}


@pytest.mark.asyncio
@pytest.mark.parametrize("response, reason", [
    (httpx.Response(200, content=archive(b"not the official one")), "공식 파일과 달라"),
    (httpx.Response(200, text="<html>로그인이 필요한 와이파이입니다</html>"), "공식 파일과 달라"),
    (httpx.Response(404), "HTTP 404"),
    (httpx.ConnectError("끊김"), "연결하지 못했습니다"),
])
async def test_never_keeps_anything_else(bin_dir, answer, response, reason):
    answer(response)
    with pytest.raises(RcloneError, match=reason) as caught:
        await install_rclone()
    assert caught.value.kind is FailureKind.NETWORK  # 연결이 돌아오면 저절로 다시 시도한다.
    assert contents(bin_dir) == {PROGRAM: b"old program"}


@pytest.mark.asyncio
async def test_computer_without_a_known_build(bin_dir, answer, monkeypatch):
    monkeypatch.setattr(rclone_install, "_BUILDS", {})
    asked = answer(httpx.Response(200, content=archive()))
    with pytest.raises(RcloneError, match="직접 넣어 주세요") as caught:
        await install_rclone()
    assert caught.value.kind is FailureKind.BLOCKED
    assert asked == []


@pytest.mark.asyncio
async def test_folder_that_cannot_be_written(bin_dir, answer):
    (bin_dir / PROGRAM).unlink()
    bin_dir.rmdir()
    bin_dir.write_text("폴더가 아닌 파일")
    answer(httpx.Response(200, content=archive()))
    with pytest.raises(RcloneError, match="저장하지 못했습니다") as caught:
        await install_rclone()
    assert caught.value.kind is FailureKind.BLOCKED


def test_every_build_has_its_own_checksum():
    names, checksums = zip(*rclone_install._BUILDS.values())
    assert len(set(names)) == len(set(checksums)) == len(rclone_install._BUILDS)
    assert all(len(bytes.fromhex(checksum)) == 32 for checksum in checksums)
