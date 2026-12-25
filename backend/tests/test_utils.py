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
from app.core.utils import (
    clean_filename,
    extract_channel_id,
    extract_twitcasting_id,
    extract_x_id,
    extract_youtube_id,
)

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


# ── 채널 주소 해석 ────────────────────────────────────────

CHZZK_ID = "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize("value", [
    "https://chzzk.naver.com/live/{id}",
    "https://chzzk.naver.com/{id}",
    "https://chzzk.naver.com/{id}/",
    "https://chzzk.naver.com/{id}/videos",
    "https://chzzk.naver.com/{id}/videos?videoType=REPLAY&page=1",
    "https://chzzk.naver.com/{id}/clips#top",
    "https://chzzk.naver.com/live/{id}/?x=1",
    "https://chzzk.naver.com/live/{id}?next=/lives/",
    "https://chzzk.naver.com/live/{id}/chat",
    "https://m.chzzk.naver.com/live/{id}",
    "HTTPS://CHZZK.NAVER.COM/live/{id}",
    "chzzk.naver.com/live/{id}",
    "  https://chzzk.naver.com/live/{id}\n",
    "{id}",
    " {id} ",
])
def test_chzzk_channel_id_from_any_channel_address(value):
    assert extract_channel_id(value.format(id=CHZZK_ID)) == CHZZK_ID


@pytest.mark.parametrize("value", ["abc123", "videos", "없는채널!!", "a?x=1"])
def test_chzzk_plain_id_is_returned_as_is(value):
    assert extract_channel_id(value) == value


@pytest.mark.parametrize("value", [
    "",
    "   ",
    "https://chzzk.naver.com",
    "https://chzzk.naver.com/",
    "https://chzzk.naver.com/live",
    "https://chzzk.naver.com/live/?x=1",
    "https://chzzk.naver.com/lives",
    "https://chzzk.naver.com/following",
    "https://chzzk.naver.com/video/1234567",
    "https://chzzk.naver.com/clips/AbCd1234",
    "https://chzzk.naver.com/category/GAME/League_of_Legends",
    f"https://chzzk.naver.com/live/{CHZZK_ID}\n{CHZZK_ID}",
    f"https://example.com/{CHZZK_ID}",
    f"https://example.com/?u=chzzk.naver.com/{CHZZK_ID}",
    f"https://chzzk.naver.com.example.com/live/{CHZZK_ID}",
    f"https://chzzk.naver.com@example.com/live/{CHZZK_ID}",
    f"example.com/chzzk.naver.com/{CHZZK_ID}",
    "https://[잘못된 주소",
])
def test_chzzk_rejects_addresses_that_are_not_channels(value):
    with pytest.raises(ValueError):
        extract_channel_id(value)


@pytest.mark.parametrize("value", [
    "https://x.com/some_user",
    "https://x.com/some_user/",
    "https://x.com/some_user?s=21",
    "https://x.com/some_user/?s=21&t=a/b",
    "https://x.com/some_user#m",
    "https://x.com/some_user/status/1234567890",
    "https://x.com/@some_user",
    "https://www.x.com/some_user",
    "https://twitter.com/some_user",
    "https://mobile.twitter.com/some_user",
    "x.com/some_user",
    "@some_user",
    "some_user",
    "some_user/",
])
def test_x_user_id_from_any_user_address(value):
    assert extract_x_id(value) == "some_user"


def test_x_numeric_id_is_returned_as_is():
    assert extract_x_id("1234567890") == "1234567890"


@pytest.mark.parametrize("value", [
    "",
    "@",
    "https://x.com",
    "https://x.com/?s=21",
    "https://x.com/i/spaces/1abcDEF",
    "https://x.com/i/broadcasts/1abcDEF",
    "https://twitter.com/i/events/1",
    "https://x.com/home",
    "https://x.com/search?q=some_user",
    "https://x.com/hashtag/rookery",
    "https://x.com/intent/user?screen_name=some_user",
    "https://netflix.com/some_user",
    "https://example.com/x.com/some_user",
    "https://x.com@example.com/some_user",
])
def test_x_rejects_addresses_that_are_not_users(value):
    with pytest.raises(ValueError):
        extract_x_id(value)


@pytest.mark.parametrize(("value", "expected"), [
    ("https://twitcasting.tv/some_user", "some_user"),
    ("https://twitcasting.tv/some_user/", "some_user"),
    ("https://twitcasting.tv/some_user/movie/123456", "some_user"),
    ("https://twitcasting.tv/some_user/?a=1", "some_user"),
    ("https://twitcasting.tv/some_user#live", "some_user"),
    ("https://ja.twitcasting.tv/some_user", "some_user"),
    ("https://twitcasting.tv/g:1234567890", "g:1234567890"),
    ("https://twitcasting.tv/g%3A1234567890", "g:1234567890"),
    ("twitcasting.tv/c:some_user/show", "c:some_user"),
    ("c:some_user", "c:some_user"),
    ("some_user", "some_user"),
])
def test_twitcasting_user_id(value, expected):
    assert extract_twitcasting_id(value) == expected


@pytest.mark.parametrize("value", [
    "",
    "https://twitcasting.tv",
    "https://twitcasting.tv/",
    "https://twitcasting.tv/developer.php",
    "https://example.com/some_user",
    "https://nottwitcasting.tv/some_user",
])
def test_twitcasting_rejects_addresses_that_are_not_users(value):
    with pytest.raises(ValueError):
        extract_twitcasting_id(value)


@pytest.mark.parametrize(("value", "expected"), [
    ("https://www.youtube.com/@Some.Handle-1#top", "@Some.Handle-1"),
    ("https://www.youtube.com/@Some.Handle-1/?si=a/b", "@Some.Handle-1"),
    ("https://m.youtube.com/@Some.Handle-1/streams", "@Some.Handle-1"),
    ("HTTPS://WWW.YOUTUBE.COM/@Some.Handle-1", "@Some.Handle-1"),
    ("youtube.com/@Some.Handle-1", "@Some.Handle-1"),
    # 이미 이 형태로 등록된 채널과 같은 ID여야 하므로 풀어 쓰지 않는다.
    ("https://www.youtube.com/@%ED%95%9C%EA%B8%80", "@%ED%95%9C%EA%B8%80"),
    ("https://www.youtube.com/channel/UC-9-kyTE8y5JhEl5xWd-R4A#a", "UC-9-kyTE8y5JhEl5xWd-R4A"),
])
def test_youtube_channel_id_from_any_channel_address(value, expected):
    assert extract_youtube_id(value) == expected


@pytest.mark.parametrize("value", [
    "https://example.com/youtube.com/@handle",
    "https://notyoutube.com/@handle",
    "https://www.youtube.com/watch?v=Kw9Q5SvDNNo&u=youtube.com/@handle",
    "https://www.youtube.com",
])
def test_youtube_rejects_addresses_that_are_not_channels(value):
    with pytest.raises(ValueError):
        extract_youtube_id(value)
