"""
test_utils.py
공통 유틸리티(파일명 정리, 채널 주소 해석) 테스트
"""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import utils as core_utils
from app.core.utils import clean_filename

# yt-dlp가 조각을 받을 때 파일명 뒤에 붙는 가장 긴 접미사
_LONGEST_SUFFIX = ".f1080p.mp4.part-Frag12345.part"


# ── 파일명 길이 ───────────────────────────────────────────


@pytest.fixture
def byte_limited(monkeypatch):
    """파일명 한도를 바이트로 재는 OS(Linux 등)를 흉내 낸다."""
    monkeypatch.setattr(core_utils, "_FILENAME_LIMIT_IN_BYTES", True, raising=False)


@pytest.mark.parametrize("title", ["가" * 300, "あ" * 300, "👩‍💻" * 100, "a가" * 200, "é" * 300])
def test_long_title_leaves_room_for_suffixes_on_byte_limited_os(byte_limited, title):
    raw = f"[스트리머] 2026-12-25 12：34 {title}"
    name = clean_filename(raw)

    assert len((name + _LONGEST_SUFFIX).encode("utf-8")) <= 255
    # 글자 중간에서 잘리면 앞부분이 원래 제목과 달라진다.
    assert raw.startswith(name)
    assert len(name.encode("utf-8")) > 190


@pytest.mark.parametrize(("title", "expected"), [
    ("가" * 66 + "ab", "가" * 66 + "ab"),       # 정확히 200바이트
    ("가" * 66 + "abc", "가" * 66 + "ab"),      # 201바이트
    ("a" * 150, "a" * 150),                      # 글자 수 제한이 먼저 걸린다
    ("a" * 151, "a" * 150),
    ("짧은 제목", "짧은 제목"),
])
def test_filename_limit_boundaries_on_byte_limited_os(byte_limited, title, expected):
    assert clean_filename(title) == expected


@pytest.mark.parametrize("title", ["가" * 300, "👩‍💻" * 100, "짧은 제목"])
def test_filename_on_windows_is_limited_by_characters_only(monkeypatch, title):
    monkeypatch.setattr(core_utils, "_FILENAME_LIMIT_IN_BYTES", False, raising=False)
    assert clean_filename(title) == title[:150]


@pytest.mark.skipif(os.name == "nt", reason="파일명 한도가 바이트인 OS")
def test_longest_filename_can_be_created(tmp_path):
    name = clean_filename("가" * 300)
    (tmp_path / (name + _LONGEST_SUFFIX)).write_text("x")


@pytest.mark.asyncio
async def test_spaces_filename_fits_byte_limited_os(byte_limited, monkeypatch, tmp_path):
    """채널 이름과 제목을 따로 잘라 이어 붙이므로 합친 길이로 다시 재야 한다."""
    from app.engine.x_spaces import engine as spaces

    monkeypatch.setattr(spaces, "get_settings", lambda: SimpleNamespace(
        resolve_ytdlp_path=lambda: "yt-dlp"
    ))
    monkeypatch.setattr(spaces.asyncio, "create_subprocess_exec", AsyncMock())

    _, path = await spaces.XSpacesEngine().start_ytdlp_recording(
        "1abc", str(tmp_path), channel_name="가" * 60, title="나" * 60
    )

    assert len((Path(path).name + ".part").encode("utf-8")) <= 255
