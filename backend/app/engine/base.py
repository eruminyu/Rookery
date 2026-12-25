"""
Rookery: 멀티 플랫폼 엔진 공통 인터페이스
Platform Enum, LiveStatus TypedDict, PlatformEngine Protocol을 정의한다.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional
from typing_extensions import TypedDict, Protocol, runtime_checkable


class Platform(str, Enum):
    """지원 플랫폼 열거형."""

    CHZZK = "chzzk"
    TWITCASTING = "twitcasting"
    X_SPACES = "x_spaces"
    YOUTUBE = "youtube"


class LiveStatus(TypedDict, total=False):
    """플랫폼 공통 라이브 상태 정보."""

    channel_id: str
    is_live: bool
    channel_name: str
    title: str
    category: str
    viewer_count: int
    thumbnail_url: str
    profile_image_url: str
    # X Spaces 전용: 녹화에 필요한 space_id
    space_id: Optional[str]
    # X Spaces 전용: 라이브 중 캡처한 dynamic m3u8 URL
    m3u8_url: Optional[str]
    # X Spaces 전용: master_playlist.m3u8 (쿼리파라미터 없음, 종료 후 ~30일 유효)
    master_url: Optional[str]


@runtime_checkable
class PlatformEngine(Protocol):
    """플랫폼 엔진 프로토콜.

    ChzzkLiveEngine, TwitcastingEngine, YoutubeLiveEngine이 이를 구현한다.
    X Spaces는 스트림 URL이 아니라 space_id로 녹화하므로 이 프로토콜을 따르지
    않고 Conductor가 별도 경로로 처리한다.

    @runtime_checkable이라 issubclass()로 검사할 수 있다. CI에 파이썬 타입
    체커가 없으므로 tests/test_engine_modules.py가 각 엔진의 준수 여부를 확인한다 —
    이 규약을 어기면 그 테스트가 알려준다.
    """

    async def check_live_status(self, channel_id: str) -> LiveStatus:
        """채널의 라이브 상태를 확인한다.

        확인하지 못했으면(네트워크 오류, 인증 만료, 요청 제한 등) 예외를 던진다.
        오프라인이라고 답하면 감시 루프가 방송이 끝난 줄 알고 녹화를 끊는다.
        """
        ...

    def get_stream_url(self, channel_id: str) -> str:
        """yt-dlp에 넘길 라이브 페이지 URL을 반환한다."""
        ...
