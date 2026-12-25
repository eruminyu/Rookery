"""
Rookery: YouTube 라이브 엔진
유튜브 채널의 라이브 상태를 HTML 스크래핑 및 yt-dlp 메타데이터 분석을 통해 감지하고 라이브 URL을 반환한다.
스트림 다운로드는 YtdlpLivePipeline에서 처리한다.
"""

from __future__ import annotations

import asyncio
import json
import re
from html import unescape

import httpx
from app.core.logger import logger
from app.core.config import get_settings
from app.core.http import get_http_client
from app.core.process import run_captured
from app.core.utils import extract_youtube_id
from app.engine.base import LiveStatus
from app.engine.youtube_cookies import is_youtube_url


_CHANNEL_NOT_FOUND = (
    "유튜브 영상/라이브 URL에서 채널을 찾지 못했습니다. "
    "채널 URL(@핸들 또는 /channel/UC...)이나 핸들을 직접 입력해 주세요."
)
_REDIRECT_CODES = (301, 302, 303, 307, 308)
_MAX_REDIRECTS = 5

#: yt-dlp로 라이브 여부를 확인하는 데 허용하는 시간(초).
_YTDLP_CHECK_TIMEOUT = 60.0
#: yt-dlp가 "지금은 방송 중이 아니다"라고 답할 때 쓰는 문구. 차단이나 네트워크 오류와 구분한다.
_NOT_LIVE_MESSAGES = ("not currently live", "will begin in", "premieres in")


async def _get_youtube_page(url: str, headers: dict[str, str]) -> httpx.Response:
    """유튜브 호스트 안에서만 리다이렉트를 따라가며 페이지를 받는다.

    자동 리다이렉트에 맡기면 유튜브 주소로 시작해도 내부망 같은 다른 호스트까지
    서버가 대신 접속하게 되므로 단계마다 목적지를 확인한다.
    """
    for _ in range(_MAX_REDIRECTS + 1):
        resp = await get_http_client().get(url, headers=headers, follow_redirects=False)
        if resp.status_code not in _REDIRECT_CODES:
            return resp
        url = str(httpx.URL(url).join(resp.headers.get("location", "")))
        if not is_youtube_url(url):
            raise ValueError(_CHANNEL_NOT_FOUND)
    raise ValueError(_CHANNEL_NOT_FOUND)


async def resolve_youtube_channel_id(value: str) -> str:
    """YouTube 입력값에서 채널 식별자(@핸들 또는 UC... ID)를 추출한다.

    라이브/영상 공유 URL(youtube.com/live/..., watch?v=..., youtu.be/...)을
    그대로 넣어도 @https://... 로 오등록되지 않도록 페이지 HTML에서 채널을 역조회한다.
    """
    raw = value.strip()
    lower = raw.lower()
    if is_youtube_url(raw) and "youtube.com/channel/" not in lower and "youtube.com/@" not in lower:
        target_url = raw if lower.startswith(("http://", "https://")) else f"https://{raw}"
        headers = {"Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8"}
        try:
            resp = await _get_youtube_page(target_url, headers)
        except (httpx.RequestError, httpx.InvalidURL) as e:
            raise ValueError(_CHANNEL_NOT_FOUND) from e

        if resp.status_code == 200:
            html = resp.text
            owner_match = re.search(r'"ownerProfileUrl":"(https?://[^"]+)"', html)
            if owner_match:
                profile_url = owner_match.group(1).replace("\\/", "/")
                try:
                    return extract_youtube_id(profile_url)
                except ValueError:
                    pass
            channel_match = re.search(r'"channelId":"(UC[A-Za-z0-9_-]{22})"', html)
            if channel_match:
                return channel_match.group(1)

        raise ValueError(_CHANNEL_NOT_FOUND)

    return extract_youtube_id(raw)


class YoutubeLiveEngine:
    """YouTube 라이브 감지 및 스트림 URL 매핑 엔진."""

    async def check_live_status(self, channel_id: str) -> LiveStatus:
        """유튜브 라이브 채널의 생방송 여부를 확인한다.

        Raises:
            RuntimeError: 페이지와 yt-dlp 모두로 확인하지 못한 경우.
        """
        if channel_id.startswith("UC"):
            url = f"https://www.youtube.com/channel/{channel_id}/live"
        else:
            handle = channel_id if channel_id.startswith("@") else f"@{channel_id}"
            url = f"https://www.youtube.com/{handle}/live"

        headers = {"Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7"}

        # 1차 체크: 가벼운 HTML 스크래핑으로 감지
        is_live = False
        html = ""
        redirected_url = url
        # 페이지를 받지 못한 이유. 받았으면 None이다.
        page_error: str | None = None

        try:
            resp = await get_http_client().get(url, headers=headers, follow_redirects=True)
            if resp.status_code == 200:
                html = resp.text
                redirected_url = str(resp.url)
                # "isLive":true 또는 "isLiveStreaming":true 확인
                # 혹은 리다이렉트된 주소가 watch?v= 인 경우
                if (
                    '"isLive":true' in html
                    or '"isLiveStreaming":true' in html
                    or ("watch?v=" in redirected_url)
                ):
                    is_live = True
            elif resp.status_code != 404:  # 404는 없는 채널이므로 방송도 없다.
                page_error = f"HTTP {resp.status_code}"
        except httpx.RequestError as e:
            page_error = str(e) or type(e).__name__

        # 2차 체크: HTML로 명확히 감지되지 않았지만 차단 등으로 인한 이슈일 수 있어 yt-dlp 덤프 백업 적용
        if not is_live:
            confirmed, yt_info = await self._check_via_ytdlp(url)
            if confirmed is None and page_error:
                raise RuntimeError(f"유튜브 방송 상태를 확인하지 못했습니다 ({page_error}).")
            is_live = bool(confirmed)
            if is_live and yt_info:
                title = yt_info.get("title", "YouTube Live")
                channel_name = yt_info.get("uploader", channel_id)
                viewer_count = yt_info.get("concurrent_viewers", 0) or 0
                thumbnail_url = yt_info.get("thumbnail", "")

                return LiveStatus(
                    channel_id=channel_id,
                    is_live=True,
                    channel_name=channel_name,
                    title=title,
                    category="YouTube Live",
                    viewer_count=viewer_count,
                    thumbnail_url=thumbnail_url,
                    profile_image_url="",
                )

        if not is_live:
            return self._offline_status(channel_id)

        # HTML 기반으로 1차 통과한 경우 메타데이터 파싱
        title = "YouTube Live"
        title_match = re.search(r'<title>(.*?) - YouTube</title>', html)
        if title_match:
            title = unescape(title_match.group(1))
            # 대기 중/오프라인 안내 문구가 포함되어 있다면 오프라인 처리
            if "대기 중" in title or "대기중" in title:
                # 실제로 방송을 송출하기 전 예약 대기 상태인 경우
                return self._offline_status(channel_id)

        channel_name = channel_id
        # JSON 문자열이라 &는 \u0026, 따옴표는 \"로 적혀 있다.
        author_match = re.search(r'"author":("(?:[^"\\]|\\.)+")', html)
        if author_match:
            try:
                channel_name = json.loads(author_match.group(1))
            except ValueError:
                pass

        viewer_count = 0
        viewer_match = re.search(
            r'"viewCount":\{\"videoViewCountRenderer\":\{\"viewCount\":\{\"simpleText\":\"(?:시청자\s*)?([0-9,]+)명?\"\}',
            html
        )
        if viewer_match:
            try:
                viewer_count = int(viewer_match.group(1).replace(",", ""))
            except ValueError:
                pass

        thumbnail_url = ""
        thumb_match = re.search(r'<link rel="image_src" href="([^"]+)"', html)
        if thumb_match:
            thumbnail_url = unescape(thumb_match.group(1))

        return LiveStatus(
            channel_id=channel_id,
            is_live=True,
            channel_name=channel_name,
            title=title,
            category="YouTube Live",
            viewer_count=viewer_count,
            thumbnail_url=thumbnail_url,
            profile_image_url="",
        )

    async def _check_via_ytdlp(self, url: str) -> tuple[bool | None, dict | None]:
        """yt-dlp 메타데이터 조회를 통해 라이브 여부를 검증한다.

        첫 값은 방송 중이면 True, 아니면 False, 확인하지 못했으면 None이다.
        """
        ytdlp_path = get_settings().resolve_ytdlp_path()
        # yt-dlp 기본 활성 런타임이 deno뿐이므로 node만 있는 환경에서도 JS 챌린지를 풀 수 있게 추가한다.
        # --simulate -j 옵션으로 스트림 다운로드 없이 JSON 메타데이터만 조회
        cmd = [ytdlp_path, url, "--simulate", "-j", "--no-warnings", "--js-runtimes", "node"]

        try:
            code, stdout, stderr = await run_captured(*cmd, timeout=_YTDLP_CHECK_TIMEOUT)
            if code == 0:
                info = json.loads(stdout)
                # yt-dlp 응답의 is_live 플래그 검증
                return (True, info) if info.get("is_live") is True else (False, None)
            if any(message in stderr.lower() for message in _NOT_LIVE_MESSAGES):
                return False, None
            logger.debug(f"[YouTube] yt-dlp로 확인하지 못함: {stderr.strip()[-300:]}")
        except asyncio.TimeoutError:
            logger.warning(f"[YouTube] yt-dlp가 {_YTDLP_CHECK_TIMEOUT:.0f}초 안에 답하지 않았습니다.")
        except Exception as e:
            logger.debug(f"[YouTube] yt-dlp 메타데이터 조회 중 예외 발생: {e}")

        return None, None

    def get_stream_url(self, channel_id: str) -> str:
        """라이브 스트림 다운로드 주소를 반환한다."""
        if channel_id.startswith("UC"):
            return f"https://www.youtube.com/channel/{channel_id}/live"
        else:
            handle = channel_id if channel_id.startswith("@") else f"@{channel_id}"
            return f"https://www.youtube.com/{handle}/live"

    @staticmethod
    def _offline_status(channel_id: str) -> LiveStatus:
        return LiveStatus(
            channel_id=channel_id,
            is_live=False,
            channel_name=channel_id,
            title="",
            category="",
            viewer_count=0,
            thumbnail_url="",
            profile_image_url="",
        )
