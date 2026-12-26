"""
Rookery: Conductor (비동기 오케스트레이터)
다중 채널 감시 루프를 관리하고, 방송 시작 시 자동 녹화를 트리거한다.
멀티 플랫폼(Chzzk, TwitCasting, X Spaces)을 단일 Conductor로 통합 관리한다.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from app.core.config import get_settings
from app.core.errors import describe_error
from app.core.logger import logger
from app.engine.auth import AuthManager
from app.engine.base import Platform
from app.engine.channel import ChannelTask
from app.engine.chat import ChatArchiver
from app.engine.downloader import ChzzkLiveEngine
from app.engine.events import EventBus
from app.engine.pipeline import YtdlpLivePipeline, RecordingState
from app.engine.spaces_recorder import SpacesRecorder
from app.engine.twitcasting import borrow_cookie_file
from app.services.notifications import NotificationKind
from app.store.repositories import ChannelRepository, LiveHistoryRepository

if TYPE_CHECKING:
    from app.services.notifications import NotificationService
    from app.engine.twitcasting import TwitcastingEngine
    from app.engine.x_spaces import XSpacesEngine
    from app.engine.youtube import YoutubeLiveEngine


class Conductor:
    """비동기 오케스트레이터.

    Python asyncio를 활용하여 단일 스레드로 수십 개의 채널을 동시 감시한다.
    Chzzk, TwitCasting, X Spaces를 통합 관리한다.

    채널 키 형식: "platform:channel_id" (예: "chzzk:abc123", "twitcasting:someuser")
    기존 Chzzk 전용 키("abc123")는 자동으로 "chzzk:abc123"으로 마이그레이션된다.

    주요 기능:
        - 채널 등록/제거 (플랫폼 포함)
        - 주기적 라이브 상태 확인
        - 방송 시작 감지 시 자동 녹화 트리거
        - 방송 종료 감지 시 녹화 중지
    """

    # 쿠키 검증 주기 (초) — 하루 1회
    _COOKIE_CHECK_INTERVAL = 86400
    # X Spaces 폴링 주기 (초) — 레이트 리밋 방어를 위해 5분 간격
    _X_SPACES_POLL_INTERVAL = 300
    # 방송을 처음 감지한 뒤 CDN이 스트림을 준비할 때까지 기다리는 시간 (초)
    _CDN_READY_DELAY = 5
    # 끊긴 녹화를 다시 시작하기 전에 두는 간격 (초)
    _RETRY_DELAY = 5
    # 다음 확인을 기다리는 동안 감시 주기 설정이 바뀌었는지 다시 읽는 간격 (초)
    _INTERVAL_RECHECK = 5
    # 이만큼(초) 데이터가 들어온 녹화는 정상으로 보고 재시도 횟수를 처음부터 다시 센다
    _HEALTHY_RECORDING_SECONDS = 60
    # 수동 녹화를 시작한 뒤 첫 데이터가 들어오는지 지켜보는 시간 (초)
    _CONFIRM_TIMEOUT = 15

    def __init__(
        self,
        auth: Optional[AuthManager] = None,
        notifier: Optional[NotificationService] = None,
        channel_repo: Optional[ChannelRepository] = None,
        history_repo: Optional[LiveHistoryRepository] = None,
        on_file_ready: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        Args:
            on_file_ready: 다 쓴 녹화 파일의 경로를 받는 함수. 예외를 던지면 안 된다.
        """
        settings = get_settings()
        self._auth = auth or AuthManager()
        self._chzzk_engine = ChzzkLiveEngine(auth=self._auth)
        self._twitcasting_engine: Optional[TwitcastingEngine] = None
        self._x_spaces_engine: Optional[XSpacesEngine] = None
        self._youtube_engine: Optional[YoutubeLiveEngine] = None
        self._channels: dict[str, ChannelTask] = {}
        self._running = False
        self._channel_repo = channel_repo or ChannelRepository()
        self._history_repo = history_repo or LiveHistoryRepository()
        self._notifier = notifier
        self._on_file_ready = on_file_ready
        self._events = EventBus()
        self._spaces = SpacesRecorder(lambda: self._get_engine(Platform.X_SPACES))
        # 즉시 스캔 이벤트: composite_key → asyncio.Event
        self._scan_events: dict[str, asyncio.Event] = {}
        # X 쿠키 유효성 상태
        self._cookie_status: dict = {"valid": True, "checked_at": None, "reason": None}
        self._last_cookie_check: Optional[datetime] = None
        self._cookie_check_task: Optional[asyncio.Task] = None
        self._stats_broadcast_task: Optional[asyncio.Task] = None
        self._load_persistence()

    def _notify(
        self,
        kind: NotificationKind,
        title: str,
        description: str = "",
        color: str = "green",
        fields: Optional[dict[str, str]] = None,
    ) -> None:
        """알림을 큐에 넣는다. 논블로킹이며 실패해도 감시 루프를 막지 않는다.

        기존에는 감시 루프 안에서 Discord 응답을 await 했기 때문에
        레이트 리밋이 걸리면 라이브 감지와 녹화 시작까지 함께 지연됐다.
        """
        if self._notifier is None:
            return
        self._notifier.notify(
            kind=kind,
            title=title,
            description=description,
            color=color,
            fields=fields,
        )

    def _get_engine(self, platform: Platform):
        """플랫폼에 맞는 엔진 인스턴스를 반환한다."""
        if platform == Platform.CHZZK:
            return self._chzzk_engine
        elif platform == Platform.TWITCASTING:
            if self._twitcasting_engine is None:
                from app.engine.twitcasting import TwitcastingEngine
                self._twitcasting_engine = TwitcastingEngine()
            return self._twitcasting_engine
        elif platform == Platform.X_SPACES:
            if self._x_spaces_engine is None:
                from app.engine.x_spaces import XSpacesEngine
                self._x_spaces_engine = XSpacesEngine()
            return self._x_spaces_engine
        elif platform == Platform.YOUTUBE:
            if self._youtube_engine is None:
                from app.engine.youtube import YoutubeLiveEngine
                self._youtube_engine = YoutubeLiveEngine()
            return self._youtube_engine
        else:
            raise ValueError(f"지원하지 않는 플랫폼: {platform}")

    @staticmethod
    def make_composite_key(platform: Platform, channel_id: str) -> str:
        """복합 키를 생성한다."""
        return f"{platform.value}:{channel_id}"

    @staticmethod
    def parse_composite_key(key: str) -> tuple[Platform, str]:
        """복합 키를 (Platform, channel_id)로 파싱한다.

        ':' 없는 레거시 키는 Chzzk 채널로 처리한다.
        """
        if ":" not in key:
            return Platform.CHZZK, key
        platform_str, channel_id = key.split(":", 1)
        try:
            return Platform(platform_str), channel_id
        except ValueError:
            logger.warning(f"알 수 없는 플랫폼 값 '{platform_str}', Chzzk으로 처리합니다.")
            return Platform.CHZZK, channel_id

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def channel_count(self) -> int:
        return len(self._channels)

    def add_channel(
        self,
        channel_id: str,
        auto_record: bool = True,
        platform: Platform = Platform.CHZZK,
    ) -> None:
        """감시할 채널을 등록한다."""
        composite_key = self.make_composite_key(platform, channel_id)

        if composite_key in self._channels:
            logger.warning(f"채널 '{composite_key}'은(는) 이미 등록되어 있습니다.")
            return

        task = ChannelTask(
            channel_id=channel_id,
            platform=platform,
            auto_record=auto_record,
        )
        self._channels[composite_key] = task
        self._scan_events[composite_key] = asyncio.Event()
        logger.info(f"채널 등록: {composite_key} (auto_record={auto_record})")

        self._channel_repo.upsert(
            composite_key=composite_key,
            platform=platform.value,
            channel_id=channel_id,
            auto_record=auto_record,
            tags=task.tags,
        )
        self._broadcast_status()

        # 이미 실행 중이면 즉시 감시 시작
        if self._running:
            task.monitor_task = asyncio.create_task(
                self._monitor_channel(composite_key)
            )

    def set_auto_record(self, composite_key: str, value: bool) -> None:
        """채널의 자동 녹화 설정을 직접 지정한다."""
        task = self._channels.get(composite_key)
        if task is None:
            raise ValueError(f"채널 '{composite_key}'을(를) 찾을 수 없습니다.")
        task.auto_record = value
        logger.info(f"[{composite_key}] 자동 녹화 {'ON' if value else 'OFF'}")
        self._channel_repo.set_auto_record(composite_key, value)
        self._broadcast_status()

    def set_channel_tags(self, composite_key: str, tags: list[str]) -> None:
        """채널의 태그를 지정한다."""
        task = self._channels.get(composite_key)
        if task is None:
            raise ValueError(f"채널 '{composite_key}'을(를) 찾을 수 없습니다.")
        task.tags = tags
        logger.info(f"[{composite_key}] 태그 변경: {tags}")
        self._channel_repo.set_tags(composite_key, tags)
        self._broadcast_status()

    def remove_tag_from_all_channels(self, tag_name: str) -> bool:
        """모든 채널에서 특정 태그를 일괄 제거한다."""
        modified_any = False
        for task in self._channels.values():
            if tag_name in task.tags:
                task.tags.remove(tag_name)
                modified_any = True

        if modified_any:
            logger.info(f"모든 채널에서 태그 삭제: {tag_name}")
            self._channel_repo.remove_tag_everywhere(tag_name)
            self._broadcast_status()

        return modified_any

    async def toggle_auto_record(self, composite_key: str) -> bool:
        """채널의 자동 녹화 설정을 토글한다.

        Returns:
            변경 후의 auto_record 값.
        """
        task = self._channels.get(composite_key)
        if task is None:
            raise ValueError(f"채널 '{composite_key}'을(를) 찾을 수 없습니다.")

        task.auto_record = not task.auto_record
        logger.info(f"[{composite_key}] 자동 녹화 {'ON' if task.auto_record else 'OFF'}")
        self._channel_repo.set_auto_record(composite_key, task.auto_record)
        self._broadcast_status()

        # 이미 라이브 중인데 auto_record를 ON으로 켰고 녹화가 안 되고 있으면 즉시 시작
        if (
            task.auto_record
            and task.is_live
            and task.platform != Platform.X_SPACES
            and (task.pipeline is None or task.pipeline.state != RecordingState.RECORDING)
        ):
            logger.info(f"[{composite_key}] 라이브 중 자동 녹화 ON → 즉시 녹화 시작")
            await self._start_recording(composite_key, channel_name=task.channel_name, title=task.title)

        return task.auto_record

    def trigger_scan_now(self, composite_key: Optional[str] = None) -> None:
        """채널 폴링 주기를 무시하고 즉시 스캔을 트리거한다.

        Args:
            composite_key: 특정 채널만 스캔. None이면 모든 채널.
        """
        if composite_key:
            event = self._scan_events.get(composite_key)
            if event:
                event.set()
                logger.info(f"[{composite_key}] 즉시 스캔 요청")
        else:
            for key, event in self._scan_events.items():
                event.set()
            logger.info(f"전체 채널 즉시 스캔 요청 ({len(self._scan_events)}개)")

    async def remove_channel(self, composite_key: str) -> None:
        """채널을 감시 목록에서 제거한다. 녹화 중이면 먼저 끝낸다."""
        task = self._channels.get(composite_key)
        if task is None:
            logger.warning(f"채널 '{composite_key}'을(를) 찾을 수 없습니다.")
            return

        # 감시부터 멈춘다. 녹화를 정리하는 사이에 새 녹화를 시작할 수 있다.
        mt = task.monitor_task
        if mt is not None and not mt.done():
            mt.cancel()

        # 녹화가 끝난 뒤에 목록에서 뺀다. 먼저 빼면 중지 함수가 채널을 찾지 못해
        # ffmpeg만 남고, 화면에서도 멈출 방법이 없어진다.
        try:
            await self._stop_recording(composite_key)
        except Exception as e:
            logger.error(f"[{composite_key}] 채널 제거 전 녹화 중지 실패: {e}")

        if self._channels.get(composite_key) is not task:
            return  # 기다리는 동안 다른 요청이 먼저 제거했다.
        self._channels.pop(composite_key)
        self._scan_events.pop(composite_key, None)
        logger.info(f"채널 제거: {composite_key}")
        self._channel_repo.delete(composite_key)
        self._broadcast_status()

    async def start(self) -> None:
        """모든 등록된 채널의 감시를 시작한다."""
        if self._running:
            logger.warning("Conductor가 이미 실행 중입니다.")
            return

        self._running = True
        logger.info(f"Conductor 시작. 감시 채널 수: {self.channel_count}")

        for composite_key, task in self._channels.items():
            task.monitor_task = asyncio.create_task(
                self._monitor_channel(composite_key)
            )

        # 쿠키 검증 루프 시작
        self._cookie_check_task = asyncio.create_task(self._cookie_check_loop())
        # 녹화 통계 실시간 브로드캐스트 루프 시작
        self._stats_broadcast_task = asyncio.create_task(self._stats_broadcast_loop())

    async def stop(self) -> None:
        """모든 감시 및 녹화를 중지한다."""
        self._running = False
        logger.info("Conductor 종료 요청...")

        # 모든 이벤트 큐 종료 신호 전송
        self.broadcast_event("shutdown")

        # ── 1단계: 모든 monitor task를 먼저 취소 ─────────────────
        # retry sleep 중이거나 _start_recording 대기 중인 task가
        # 새 녹화를 시작하지 못하도록 recording stop보다 먼저 처리한다.
        monitors: set[asyncio.Task] = set()
        for task in self._channels.values():
            mt = task.monitor_task
            if mt is not None and not mt.done():
                mt.cancel()
                monitors.add(mt)
        if monitors:
            # 상태를 조회하던 yt-dlp를 끝내는 데 잠깐 걸린다.
            await asyncio.wait(monitors, timeout=5.0)

        if self._cookie_check_task is not None and not self._cookie_check_task.done():
            self._cookie_check_task.cancel()

        if self._stats_broadcast_task is not None and not self._stats_broadcast_task.done():
            self._stats_broadcast_task.cancel()

        # ── 2단계: 준비 중이거나 실행 중인 녹화 중지 ─────────────
        # 하나를 끝내는 데 10초까지 걸릴 수 있어 한꺼번에 처리한다.
        await self._stop_many(
            [
                key
                for key, task in self._channels.items()
                if task.is_starting or task.is_recording or task.pipeline or task.chat_archiver
            ]
        )

        # 감시를 다시 켰을 때 진행 중인 방송을 '시작'으로 감지해 이어서 녹화하게 한다.
        for task in self._channels.values():
            task.is_live = False

        logger.info("Conductor 종료 완료.")

    async def close(self) -> None:
        """앱을 끝낼 때 부른다. 감시를 멈추고 엔진이 따로 돌리던 작업까지 끝낸다."""
        await self.stop()
        if self._x_spaces_engine is not None:
            await self._x_spaces_engine.close()

    async def _stop_many(self, composite_keys: list[str]) -> None:
        """여러 채널의 녹화를 동시에 중지한다. 하나가 실패해도 나머지는 끝까지 중지한다."""
        results = await asyncio.gather(
            *(self._stop_recording(key) for key in composite_keys), return_exceptions=True
        )
        for key, result in zip(composite_keys, results):
            if isinstance(result, Exception):
                logger.error(f"[{key}] 녹화 중지 실패: {result}")

    async def _stats_broadcast_loop(self) -> None:
        """녹화 중인 채널이 있을 때 2초마다 통계를 SSE로 브로드캐스트한다."""
        while self._running:
            await asyncio.sleep(2.0)
            any_recording = any(t.is_recording for t in self._channels.values())
            if any_recording and self._events.subscriber_count:
                self._broadcast_status()

    async def _cookie_check_loop(self) -> None:
        """X 쿠키 유효성을 하루 1회 주기로 검증한다."""
        while self._running:
            try:
                # 마지막 검증 이후 24시간이 지났을 때만 실행
                now = datetime.now()
                if (
                    self._last_cookie_check is None
                    or (now - self._last_cookie_check).total_seconds() >= self._COOKIE_CHECK_INTERVAL
                ):
                    await self._check_x_cookie()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"쿠키 검증 루프 오류: {e}")

            # 1시간마다 깨어나서 24시간 경과 여부 확인
            await asyncio.sleep(3600)

    async def _check_x_cookie(self) -> None:
        """X 쿠키 유효성을 검증하고 만료 시 Discord 알림을 전송한다."""
        from app.engine.x_spaces import verify_cookie

        settings = get_settings()
        cookie_file = settings.x_cookie_file

        # X Spaces 채널이 없으면 검증 생략
        has_spaces = any(
            t.platform == Platform.X_SPACES for t in self._channels.values()
        )
        if not has_spaces:
            return

        if not cookie_file:
            self._cookie_status = {
                "valid": False,
                "checked_at": datetime.now().isoformat(),
                "reason": "쿠키 파일 경로가 설정되지 않았습니다.",
            }
            self._last_cookie_check = datetime.now()
            return

        logger.info("X 쿠키 유효성 검증 중...")
        result = await verify_cookie(cookie_file)
        prev_valid = self._cookie_status.get("valid", True)
        self._cookie_status = result
        self._last_cookie_check = datetime.now()

        if not result["valid"]:
            logger.warning(f"X 쿠키 만료 감지: {result.get('reason')}")
            # 이전에 유효했거나 처음 감지된 경우에만 알림 (반복 알림 방지)
            if prev_valid:
                self._notify(
                    NotificationKind.COOKIE_EXPIRED,
                    title="⚠️ X 쿠키 만료",
                    description=(
                        "X Spaces 쿠키가 만료되었습니다.\n"
                        "설정 페이지에서 쿠키 파일을 갱신해주세요."
                    ),
                    color="red",
                    fields={"이유": result.get("reason") or "알 수 없음"},
                )
        else:
            logger.info("X 쿠키 유효성 확인 완료: 정상")

    def get_cookie_status(self) -> dict:
        """X 쿠키 유효성 상태를 반환한다."""
        return dict(self._cookie_status)

    async def download_space(self, space_url: str) -> dict:
        """Space URL로 직접 다운로드한다.

        채널 등록 없이 space_url만으로 즉시 다운로드 가능.
        UserTweets API를 사용하지 않으므로 레이트 리밋 문제 없음.

        Args:
            space_url: X/Twitter Space URL (https://x.com/i/spaces/...)

        Returns:
            성공: {"started": True, "space_id": ..., "title": ..., "state": ..., "output": ...}
            실패: {"error": "오류 메시지"}
        """
        from app.engine.x_spaces import XSpacesEngine

        engine: XSpacesEngine = self._get_engine(Platform.X_SPACES)
        settings = get_settings()

        return await engine.download_by_space_url(
            space_url=space_url,
            output_dir=settings.download_dir,
            cookie_file=settings.x_cookie_file,
        )

    async def capture_space(self, username: str) -> dict:
        """X Spaces 채널의 m3u8 URL을 즉시 1회 조회한다.

        Discord /capture-space 커맨드에서 호출. 레이트 리밋 문제로 자동 폴링을
        비활성화한 대신 사용자가 원하는 시점에 수동으로 캡처를 트리거한다.

        Returns:
            {
                "captured": bool,
                "m3u8_url": str | None,
                "is_live": bool,
                "title": str | None,
                "channel_name": str | None,
            }
        """
        composite_key = self.make_composite_key(Platform.X_SPACES, username)
        task = self._channels.get(composite_key)

        if task is None:
            return {"captured": False, "m3u8_url": None, "is_live": False,
                    "title": None, "channel_name": None, "error": f"등록되지 않은 채널: {username}"}

        try:
            engine = self._get_engine(Platform.X_SPACES)
            status = await engine.check_live_status(username)
        except Exception as e:
            logger.error(f"[{composite_key}] capture_space 조회 실패: {e}")
            return {"captured": False, "m3u8_url": None, "is_live": False,
                    "title": None, "channel_name": None, "error": describe_error(e)}

        # 상태 업데이트
        # is_live는 감시 루프만 바꾼다. 여기서 먼저 바꾸면 루프가 시작과 종료를 놓쳐
        # 자동 녹화가 시작되지 않거나 끝난 Space가 정리되지 않는다. 대신 루프를 바로 깨운다.
        if status["is_live"] != task.is_live:
            self.trigger_scan_now(composite_key)
        task.channel_name = status.get("channel_name")
        task.title = status.get("title")
        task._current_space_id = status.get("space_id")

        new_m3u8 = status.get("m3u8_url")
        if new_m3u8:
            task.captured_m3u8_url = new_m3u8
            task.captured_m3u8_at = datetime.now().isoformat()
            self._save_capture_state(composite_key)
            self._broadcast_status()
            logger.info(f"[{composite_key}] capture_space: m3u8 URL 캡처 완료")

        return {
            "captured": bool(new_m3u8),
            "m3u8_url": new_m3u8,
            "is_live": status["is_live"],
            "title": status.get("title"),
            "channel_name": status.get("channel_name"),
        }

    def _save_capture_state(self, composite_key: str) -> None:
        """X Spaces 캡처 URL 상태를 저장한다.

        기존에는 채널 하나가 바뀔 때마다 전체 목록을 JSON으로 다시 썼다.
        지금은 해당 행만 UPDATE 한다.
        """
        task = self._channels.get(composite_key)
        if task is None:
            return
        try:
            self._channel_repo.update_capture(
                composite_key=composite_key,
                captured_m3u8_url=task.captured_m3u8_url,
                captured_m3u8_at=task.captured_m3u8_at,
                master_url=task.master_url,
                master_url_captured_at=task.master_url_captured_at,
                master_url_file=task.master_url_file,
            )
        except Exception as e:
            logger.error(f"[{composite_key}] 캡처 상태 저장 실패: {e}")

    def _broadcast_status(self) -> None:
        """현재 전체 채널 상태를 SSE로 밀어낸다."""
        self._events.publish("status_update", self.get_all_status())

    # ── SSE 이벤트 Pub-Sub ─────────────────────────────────

    def add_event_queue(self, queue: asyncio.Queue) -> None:
        self._events.subscribe(queue)

    def remove_event_queue(self, queue: asyncio.Queue) -> None:
        self._events.unsubscribe(queue)

    def close_event_streams(self) -> None:
        """대시보드의 이벤트 연결을 모두 끝낸다."""
        self._events.close()

    def broadcast_event(self, event_type: str, data: Optional[dict | list] = None) -> None:
        self._events.publish(event_type, data)

    def _load_persistence(self) -> None:
        """저장소에서 채널 목록을 복원한다."""
        try:
            records = self._channel_repo.list_all()
        except Exception as e:
            logger.error(f"채널 목록 로드 실패: {e}")
            return

        for record in records:
            try:
                platform = Platform(record["platform"])
            except ValueError:
                logger.warning(
                    f"알 수 없는 플랫폼 '{record['platform']}', Chzzk으로 처리합니다."
                )
                platform = Platform.CHZZK

            composite_key = self.make_composite_key(platform, record["channel_id"])
            task = ChannelTask(
                channel_id=record["channel_id"],
                platform=platform,
                auto_record=record["auto_record"],
                tags=list(record["tags"]),
            )
            # X Spaces 캡처 URL 복원
            if platform == Platform.X_SPACES:
                task.captured_m3u8_url = record["captured_m3u8_url"]
                task.captured_m3u8_at = record["captured_m3u8_at"]
                task.master_url = record["master_url"]
                task.master_url_captured_at = record["master_url_captured_at"]
                task.master_url_file = record["master_url_file"]

            self._channels[composite_key] = task
            self._scan_events[composite_key] = asyncio.Event()

        if records:
            logger.info(f"채널 목록 로드 완료 ({len(records)}개)")

    def _poll_interval_for(self, task: Optional[ChannelTask]) -> int:
        """이 채널을 몇 초마다 확인할지 정한다.

        X Spaces는 X API의 레이트 리밋이 빡빡해 짧은 주기로 돌면 차단당한다.
        """
        if task and task.platform == Platform.X_SPACES:
            return self._X_SPACES_POLL_INTERVAL
        return get_settings().monitor_interval

    @staticmethod
    def _apply_status(task: ChannelTask, status: dict) -> None:
        """조회한 라이브 상태를 채널에 반영한다."""
        task.is_live = status["is_live"]
        # 조회 오류는 풀렸지만 녹화 오류는 남아 있을 수 있다.
        task.last_error = task.record_error
        task.channel_name = status.get("channel_name")
        task.title = status.get("title")
        task.category = status.get("category")
        task.viewer_count = status.get("viewer_count", 0)
        task.thumbnail_url = status.get("thumbnail_url")
        task.profile_image_url = status.get("profile_image_url")

    @staticmethod
    def _visible_state(task: ChannelTask) -> tuple:
        """화면에 보이는 채널 정보. 바뀌었을 때만 다시 보내려고 비교한다."""
        return (
            task.is_live, task.last_error, task.channel_name, task.title, task.category,
            task.viewer_count, task.thumbnail_url, task.profile_image_url,
        )

    def _capture_space_master_url(
        self, composite_key: str, task: ChannelTask, status: dict
    ) -> None:
        """X Spaces의 master URL을 Space당 한 번만 붙잡아 둔다.

        dynamic m3u8 URL은 금방 만료되지만 master URL은 종료 후에도 한동안 살아 있어,
        실시간 녹화가 실패해도 수동으로 받아낼 마지막 수단이 된다. 그래서 파일로도
        남기고 알림으로도 보낸다.
        """
        task._current_space_id = status.get("space_id")
        new_master = status.get("master_url")
        new_m3u8 = status.get("m3u8_url")

        # 이미 잡아둔 Space라면 다시 알리지 않는다.
        if not new_master or task.master_url:
            return

        now_iso = datetime.now().isoformat()
        task.master_url = new_master
        task.master_url_captured_at = now_iso
        task.captured_m3u8_url = new_m3u8
        task.captured_m3u8_at = now_iso
        # master URL을 파일로 저장 (녹화 실패 시 백업)
        task.master_url_file = self._spaces.save_master_url_file(
            task, new_master, task._current_space_id
        )
        logger.info(
            f"[{composite_key}] 🎙️ Space master URL 캡처 완료 "
            f"(space_id={task._current_space_id})"
        )
        self._save_capture_state(composite_key)
        self._broadcast_status()
        # 알림: master URL 캡처 + 자동 녹화 상태 안내
        # (Master URL은 1024자를 넘을 수 있어 알림 계층에서 분할 전송한다)
        rec_status = (
            "🔴 자동 녹화 시작됨 (실시간 저장 중)"
            if task.auto_record
            else "⏸️ 자동 녹화 OFF — 아래 URL로 수동 다운로드 가능"
        )
        self._notify(
            NotificationKind.SPACE_DETECTED,
            title="🎙️ X Spaces 감지",
            description=(
                f"**@{task.channel_name or task.channel_id}** — "
                f"{task.title or 'X Spaces'}\n{rec_status}"
            ),
            color="blue",
            fields={
                "Master URL": new_master,
                "URL 파일": (
                    f"`{task.master_url_file}`"
                    if task.master_url_file
                    else "저장 실패"
                ),
            },
        )

    def _record_live_detection(self, composite_key: str) -> None:
        """라이브 감지를 하루 1회 저장소에 남긴다 (날짜 경계는 저장소가 처리).

        메모리에만 두면 재시작할 때마다 통계가 초기화된다. 기록에 실패해도
        감시는 계속돼야 하므로 예외를 삼킨다.
        """
        try:
            self._history_repo.record_detection(composite_key)
        except Exception as e:
            logger.error(f"[{composite_key}] 라이브 감지 기록 실패: {e}")

    async def _handle_live_started(self, composite_key: str, task: ChannelTask) -> None:
        """방송 시작을 알리고, 자동 녹화가 켜져 있으면 녹화를 시작한다."""
        logger.info(
            f"[{composite_key}] 🔴 방송 시작 감지! "
            f"스트리머: {task.channel_name}, 제목: {task.title}"
        )
        # 새 방송이므로 지난 방송의 오류 표시와 재시도 횟수를 이어받지 않는다.
        task.clear_record_error()
        task.retry_count = 0
        # 감지 즉시 알림 — 녹화 준비(CDN 대기 5초 + yt-dlp 기동)를
        # 기다리지 않는다. 녹화 결과는 별도 알림으로 이어진다.
        # X Spaces는 master URL 캡처 알림이 이 역할을 대신한다.
        if task.platform != Platform.X_SPACES:
            self._notify(
                NotificationKind.LIVE_DETECTED,
                title="🔴 방송 시작",
                description=(
                    f"**{task.channel_name or task.channel_id}**\n"
                    f"{task.title or '제목 없음'}"
                ),
                color="green",
                fields={
                    "플랫폼": task.platform.value,
                    "카테고리": task.category or "N/A",
                    "자동 녹화": "ON" if task.auto_record else "OFF",
                },
            )

        if task.auto_record:
            await self._start_recording(
                composite_key,
                channel_name=task.channel_name,
                title=task.title,
            )

    async def _handle_live_ended(self, composite_key: str, task: ChannelTask) -> None:
        """방송 종료를 처리한다."""
        logger.info(f"[{composite_key}] ⚫ 방송 종료 감지.")
        # X Spaces: 다음 Space를 위해 master_url 초기화
        if task.platform == Platform.X_SPACES:
            task.clear_space_capture()
            self._save_capture_state(composite_key)
            self._broadcast_status()
            logger.info(f"[{composite_key}] 🎙️ Space 종료 — master URL 초기화 완료.")
        # 녹화를 포기한 방송이었다면, 나중에 화면을 보는 사람도 알 수 있게 오류를 남긴다.
        if not task.recording_gave_up:
            task.clear_record_error()
        await self._stop_recording(composite_key)

    async def _retry_stalled_recording(self, composite_key: str, task: ChannelTask) -> None:
        """방송은 켜져 있는데 녹화가 멈춘 경우 다시 시작한다."""
        if task.is_starting or task.is_recording or not task.recording_broke_off:
            return

        # 한동안 잘 되던 녹화가 끊긴 것이면 새로 생긴 문제다. 횟수를 이어서 세면
        # 긴 방송에서 가끔 끊기는 것만으로 한도를 다 써서 녹화를 포기하게 된다.
        if task.recorded_seconds >= self._HEALTHY_RECORDING_SECONDS:
            task.retry_count = 0

        max_retries = get_settings().max_record_retries
        if task.retry_count < max_retries:
            task.retry_count += 1
            logger.warning(
                f"[{composite_key}] 녹화 중단 감지. "
                f"자동 재녹화 시도 ({task.retry_count}/{max_retries})..."
            )
            await asyncio.sleep(self._RETRY_DELAY)
            # 기다리는 동안 앱이 종료되거나 사용자가 녹화를 중지했으면 새 녹화를 띄우지 않는다.
            if not self._running or not task.auto_record or not task.recording_broke_off:
                return
            await self._start_recording(
                composite_key,
                channel_name=task.channel_name,
                title=task.title,
                is_retry=True,
            )
        elif max_retries and task.retry_count == max_retries:
            # 한 번만 알리고 더는 시도하지 않도록 카운트를 한 칸 더 올린다.
            task.retry_count += 1
            reason = task.record_error
            task.fail_recording("최대 재시도 횟수 초과로 녹화 중단됨")
            task.recording_gave_up = True
            logger.error(
                f"[{composite_key}] 최대 재시도 횟수 초과. "
                f"녹화 시작 버튼으로 수동 재시작하세요."
            )
            self._notify(
                NotificationKind.RECORDING_FAILED,
                title="❌ 녹화 중단",
                description=(
                    f"채널: **{task.display_name}**\n"
                    f"방송은 이어지고 있지만 {max_retries}번 다시 시도해도 녹화되지 않아 멈췄습니다.\n"
                    "대시보드의 녹화 버튼으로 다시 시작할 수 있습니다."
                ),
                color="red",
                fields={"마지막 오류": reason} if reason else None,
            )
            self._broadcast_status()

    async def _wait_for_next_scan(self, composite_key: str) -> None:
        """다음 확인까지 기다린다. 즉시 스캔 요청이 오면 기다리지 않고 깨어난다.

        짧게 나눠 기다리면서 주기를 다시 읽는다. 설정에서 주기를 줄였을 때
        이미 시작한 긴 대기가 끝날 때까지 기다리지 않는다.
        """
        scan_event = self._scan_events.get(composite_key)
        if scan_event is None:
            await asyncio.sleep(self._poll_interval_for(self._channels.get(composite_key)))
            return
        waited = 0.0
        while self._running:
            remaining = self._poll_interval_for(self._channels.get(composite_key)) - waited
            if remaining <= 0:
                return
            step = min(remaining, self._INTERVAL_RECHECK)
            try:
                await asyncio.wait_for(scan_event.wait(), timeout=step)
                scan_event.clear()
                return
            except asyncio.TimeoutError:
                waited += step

    async def _monitor_channel(self, composite_key: str) -> None:
        """단일 채널의 라이브 상태를 주기적으로 확인한다.

        한 번 도는 동안 하는 일은 네 가지다 — 상태 조회, 채널에 반영,
        상태 변화에 따른 처리, 다음 차례까지 대기. 각 처리는 아래 메서드로 나눠 두었고
        여기서는 어떤 조건에 무엇이 일어나는지만 읽히게 한다.
        """
        task = self._channels.get(composite_key)

        logger.info(f"[{composite_key}] 감시 시작 (주기: {self._poll_interval_for(task)}초)")

        while self._running:
            try:
                task = self._channels.get(composite_key)
                if task is None:
                    break

                engine = self._get_engine(task.platform)
                status = await engine.check_live_status(task.channel_id)

                was_live = task.is_live
                before = self._visible_state(task)
                self._apply_status(task, status)

                if task.platform == Platform.X_SPACES:
                    self._capture_space_master_url(composite_key, task, status)

                if status["is_live"]:
                    self._record_live_detection(composite_key)

                # 아래 처리는 녹화 준비까지 기다리므로 오래 걸린다. 화면부터 갱신한다.
                if self._visible_state(task) != before:
                    self._broadcast_status()

                # ── 방송 시작 감지 ──
                if status["is_live"] and not was_live:
                    await self._handle_live_started(composite_key, task)

                # ── 방송 종료 감지 ──
                elif not status["is_live"] and was_live:
                    await self._handle_live_ended(composite_key, task)

                # ── 채팅 아카이빙 동적 시작 (녹화 도중 설정을 켠 경우) ──
                elif (
                    status["is_live"]
                    and task.pipeline is not None
                    and task.pipeline.state == RecordingState.RECORDING
                    and task.chat_archiver is None
                ):
                    await self._start_chat_archiver(composite_key, task, reason="동적 시작")

                # ── 녹화가 끊겼으면 자동 재시작 ──
                elif status["is_live"] and task.auto_record:
                    await self._retry_stalled_recording(composite_key, task)

            except asyncio.CancelledError:
                break
            except BaseException as e:
                message = f"감시 오류: {describe_error(e)}"
                # 서버 장애처럼 같은 오류가 이어질 때 확인할 때마다 긴 기록을 남기지 않는다.
                repeated = task.last_error == message
                task.last_error = message
                logger.error(f"[{composite_key}] {message}", exc_info=None if repeated else e)
                if not repeated:
                    self._broadcast_status()

            await self._wait_for_next_scan(composite_key)

    async def _start_chat_archiver(
        self,
        composite_key: str,
        task: ChannelTask,
        reason: str = "시작",
    ) -> None:
        """녹화 중인 채널의 채팅 아카이빙을 시작한다.

        녹화 시작 직후와, 녹화 도중 설정을 켠 경우 양쪽에서 호출된다.
        채팅 저장 실패가 녹화를 중단시켜서는 안 되므로 예외를 삼킨다.
        """
        # 채팅 아카이빙은 Chzzk만 지원한다.
        if task.platform != Platform.CHZZK:
            return
        if not get_settings().chat_archive_enabled:
            return
        if task.chat_archiver is not None:
            return

        pipeline = task.pipeline
        if pipeline is None:
            return

        try:
            output_file = pipeline.get_status().get("output_path")
            if not output_file:
                return

            chat_file = Path(output_file).with_suffix(".jsonl")
            archiver = ChatArchiver(
                channel_id=task.channel_id,
                output_path=chat_file,
                auth=self._auth,
            )
            await archiver.start()
            task.chat_archiver = archiver
            logger.info(f"[{composite_key}] 채팅 아카이빙 {reason}: {chat_file}")
        except Exception as e:
            logger.error(f"[{composite_key}] 채팅 아카이빙 {reason} 실패: {e}")

    async def _stop_recording(self, composite_key: str) -> None:
        """채널의 녹화 및 채팅 아카이빙을 중지한다. 준비 중이면 준비를 취소한다."""
        task = self._channels.get(composite_key)
        if task is None:
            return

        starting = task.start_task
        if starting is not None and not starting.done():
            starting.cancel()
            await asyncio.wait({starting})

        # X Spaces 녹화 중지
        if task.platform == Platform.X_SPACES:
            await self._stop_spaces_recording(composite_key)
            return

        # Chzzk/TwitCasting/YouTube 파이프라인 중지
        pipe, watcher = task.pipeline, task.watch_task
        if pipe is not None and pipe.state in (RecordingState.RECORDING, RecordingState.STOPPING):
            await pipe.stop_recording()
            await self._wait_result_recorded(watcher)

        # 채팅 아카이빙 중지
        archiver = task.chat_archiver
        if archiver is not None:
            try:
                await archiver.stop()
                task.chat_archiver = None
            except Exception as e:
                logger.error(f"[{composite_key}] 채팅 아카이빙 중지 실패: {e}")

        # 파이프라인 레퍼런스 정리 (모니터 루프의 의도치 않은 자동 재시작 방지)
        # 기다리는 동안 새 녹화가 시작됐다면 그 핸들까지 지우면 안 된다.
        if task.pipeline is pipe:
            task.pipeline = None
        # 정지 후 프론트엔드에 즉시 상태 업데이트
        self._broadcast_status()

    @staticmethod
    async def _wait_result_recorded(watcher: Optional[asyncio.Task]) -> None:
        """끝난 녹화의 이력과 알림이 남을 때까지 기다린다.

        앱을 종료하는 중이면 기다리지 않는 순간 저장소가 먼저 닫혀 기록이 사라진다.
        """
        if watcher is not None:
            await asyncio.wait({watcher}, timeout=5.0)

    async def _start_recording(
        self,
        composite_key: str,
        channel_name: Optional[str] = None,
        title: Optional[str] = None,
        is_retry: bool = False,
    ) -> None:
        """채널의 녹화를 시작하고, 준비가 끝나거나 취소될 때까지 기다린다.

        자동 감지·수동 버튼·자동 녹화 켜기·재시도가 모두 여기로 온다. 준비에 10초 넘게
        걸릴 수 있어, 그사이 다른 경로가 또 부르면 같은 방송에 녹화기가 두 개 붙었다.
        준비는 채널당 하나만 두고 겹친 요청은 그 결과를 함께 기다린다.
        """
        task = self._channels.get(composite_key)
        if task is None:
            return

        if not task.is_starting:
            if task.is_recording:
                return
            start = (
                self._start_spaces_recording
                if task.platform == Platform.X_SPACES
                else self._start_stream_recording
            )
            task.start_task = asyncio.create_task(
                start(composite_key, task, channel_name, title, is_retry)
            )
        await asyncio.wait({task.start_task})

    async def _start_stream_recording(
        self,
        composite_key: str,
        task: ChannelTask,
        channel_name: Optional[str],
        title: Optional[str],
        is_retry: bool,
    ) -> None:
        """Chzzk/TwitCasting/YouTube 녹화를 시작한다."""
        name = channel_name or task.display_name
        # 실패할 수 있는 일보다 먼저 바꿔 둔다. 앞 녹화가 남아 있으면 그 녹화가 잘 되던
        # 시간 때문에 재시도 횟수를 매번 처음부터 다시 세게 된다.
        previous = task.pipeline
        pipeline = YtdlpLivePipeline(channel_id=task.channel_id)
        task.pipeline = pipeline
        try:
            settings = get_settings()
            quality = settings.recording_quality or "best"
            engine = self._get_engine(task.platform)
            live_url = engine.get_stream_url(task.channel_id)
            # 치지직 쿠키는 .naver.com 도메인 전용이므로 다른 플랫폼 녹화에 섞이지 않게 격리한다.
            cookie_str = self._auth.get_ytdlp_cookies() if task.platform == Platform.CHZZK else None

            # 최초 감지 시 CDN이 스트림 URL을 준비하는 시간을 확보
            if not is_retry:
                logger.debug(f"[{composite_key}] 스트림 CDN 준비 대기 ({self._CDN_READY_DELAY}초)...")
                await asyncio.sleep(self._CDN_READY_DELAY)
                if not self._running:
                    return

            # 고른 저장 형식이 이 방송과 맞지 않아 바로 죽은 것일 수 있다.
            # 형식보다 녹화가 먼저이므로 가장 튼튼한 TS로 다시 시도한다.
            container = (
                "ts" if is_retry and previous is not None and previous.died_without_data else None
            )

            # URL 추출이 끝나면 사본은 필요 없다. 녹화 중인 ffmpeg는 쿠키 파일을 읽지 않는다.
            with borrow_cookie_file(live_url) as fallback_cookie_file:
                await pipeline.start_recording(
                    stream_obj=live_url,
                    streamer_name=channel_name or task.channel_name,
                    title=title or task.title,
                    quality=quality,
                    cookie_str=cookie_str,
                    fallback_cookie_file=fallback_cookie_file,
                    container=container,
                )
            task.clear_record_error()
            task.watch_task = asyncio.create_task(
                self._watch_recording(composite_key, task, pipeline, name)
            )
            logger.info(f"[{composite_key}] 자동 라이브 녹화 시작 (quality={quality}).")

            # ── 알림: 녹화 시작 (재시도 시엔 생략) ──
            if not is_retry:
                self._notify(
                    NotificationKind.RECORDING_STARTED,
                    title="🎬 녹화 시작",
                    description=f"채널: **{name}**\n제목: {title or task.title or 'N/A'}",
                    color="green",
                    fields={"화질": quality, "플랫폼": task.platform.value},
                )

            # ── 채팅 아카이빙 시작 ──
            await self._start_chat_archiver(composite_key, task)
        except Exception as e:
            reason = describe_error(e)
            task.fail_recording(f"녹화 시작 오류: {reason}")
            logger.error(f"[{composite_key}] 녹화 시작 실패: {e}")

            # 재시도 실패는 알리지 않는다. 방송이 막 끝난 직후에는 플랫폼이 잠시 더
            # '방송 중'이라고 답해, 정상으로 끝난 녹화가 실패로 전해진다.
            # 정말 녹화하지 못하고 있으면 재시도를 포기할 때 한 번 알린다.
            if not is_retry:
                self._notify(
                    NotificationKind.RECORDING_FAILED,
                    title="❌ 녹화 시작 실패",
                    description=f"채널: **{name}**\n오류: {reason}",
                    color="red",
                )

        # 녹화 시작/실패 후 프론트엔드에 즉시 상태 업데이트
        self._broadcast_status()

    async def _watch_recording(
        self, composite_key: str, task: ChannelTask, pipeline: YtdlpLivePipeline, name: str
    ) -> None:
        """녹화가 끝나기를 기다렸다가 이력과 알림을 남긴다.

        방송이 끝났든, 오류로 끊겼든, 사용자가 중지했든 여기 한 곳을 지난다.
        그래서 기록이 빠지거나 두 번 남지 않는다.
        """
        await pipeline.wait_finished()
        if pipeline.failure:
            task.fail_recording(f"녹화가 끊겼습니다: {pipeline.failure}")
        self._record_result(composite_key, task, name, pipeline.get_status(), pipeline.failure)
        self._broadcast_status()

    def _record_result(
        self,
        composite_key: str,
        task: ChannelTask,
        name: str,
        status: dict,
        error: Optional[str],
    ) -> None:
        """끝난 녹화를 이력에 저장하고 알린다."""
        size = status.get("file_size_bytes") or 0
        if not size:
            return  # 받은 데이터가 없으면 남은 파일도 없다.

        self._save_live_history(composite_key, task, status, name)
        # 도중에 끊긴 파일도 그 지점까지는 온전한 녹화본이다.
        if self._on_file_ready is not None and status.get("output_path"):
            self._on_file_ready(status["output_path"])

        duration = status.get("duration_seconds") or 0
        fields = {
            "녹화 시간": f"{duration // 60:.0f}분 {duration % 60:.0f}초",
            "파일 크기": f"{size / (1024 * 1024):.1f} MB",
            "저장 경로": str(status.get("output_path") or "N/A"),
        }
        if error is None:
            self._notify(
                NotificationKind.RECORDING_COMPLETED,
                title="⏹ 녹화 완료",
                description=f"채널: **{name}**",
                color="blue",
                fields=fields,
            )
            return

        will_retry = task.auto_record and get_settings().max_record_retries > 0
        self._notify(
            NotificationKind.RECORDING_FAILED,
            title="⚠️ 녹화 끊김",
            description=f"채널: **{name}**\n" + (
                "방송이 이어지고 있으면 자동으로 다시 녹화합니다."
                if will_retry
                else "이어서 녹화하려면 대시보드에서 녹화 버튼을 눌러주세요."
            ),
            color="yellow",
            fields={"이유": error, **fields},
        )

    async def _start_spaces_recording(
        self,
        composite_key: str,
        task: ChannelTask,
        channel_name: Optional[str],
        title: Optional[str],
        is_retry: bool,
    ) -> None:
        """X Spaces 녹화를 시작한다 (프로세스 관리는 SpacesRecorder가 담당)."""
        display_name = channel_name or task.display_name

        try:
            await self._spaces.start(task, channel_name=channel_name, title=title)
            task.clear_record_error()
            task.watch_task = asyncio.create_task(
                self._watch_spaces(composite_key, task, display_name, is_retry)
            )
            logger.info(
                f"[{composite_key}] X Spaces 녹화 시작 "
                f"(space_id={task._current_space_id})."
            )
            if not is_retry:
                self._notify(
                    NotificationKind.RECORDING_STARTED,
                    title="🎬 Spaces 녹화 시작",
                    description=f"채널: **{display_name}**\n제목: {title or 'N/A'}",
                    color="green",
                    fields={"플랫폼": "X Spaces"},
                )
        except Exception as e:
            logger.error(f"[{composite_key}] Spaces 녹화 시작 실패: {e}")
            self._fail_spaces(task, display_name, describe_error(e), notify=not is_retry)

        self._broadcast_status()

    async def _watch_spaces(
        self, composite_key: str, task: ChannelTask, name: str, is_retry: bool
    ) -> None:
        """Spaces 녹화가 끝나기를 기다렸다가 이력과 알림을 남긴다."""
        result = await self._spaces.wait(task, label=composite_key)
        self._record_result(composite_key, task, name, result.status, result.error)
        if result.error:
            # yt-dlp는 뜬 다음에야 주소를 찾는다. 받은 것 없이 끝났으면 시작에 실패한 것이다.
            never_started = not result.status["file_size_bytes"]
            self._fail_spaces(task, name, result.error, notify=never_started and not is_retry)
        if task.spaces_ended and task.recorded_seconds >= self._HEALTHY_RECORDING_SECONDS:
            # Spaces는 5분마다 확인한다. 잘 되던 녹화가 끊긴 것이면 그만큼 놓치므로 바로
            # 확인한다. 곧바로 실패한 녹화까지 깨우면 X에 요청이 몰려 차단될 수 있다.
            self.trigger_scan_now(composite_key)
        self._broadcast_status()

    def _fail_spaces(self, task: ChannelTask, name: str, reason: str, notify: bool) -> None:
        """Spaces 녹화 실패를 화면에 남기고 필요하면 알린다."""
        task.fail_recording(f"Spaces 녹화 오류: {reason}")
        if notify:
            self._notify(
                NotificationKind.RECORDING_FAILED,
                title="❌ Spaces 녹화 시작 실패",
                description=f"채널: **{name}**\n오류: {reason}",
                color="red",
            )

    async def _stop_spaces_recording(self, composite_key: str) -> None:
        """X Spaces 녹화 프로세스를 종료한다."""
        task = self._channels.get(composite_key)
        if task is None:
            return
        task.spaces_ended = False  # 사용자가 멈춘 녹화는 다시 시작하지 않는다.
        if task.spaces_process is None:
            return

        watcher = task.watch_task
        await self._spaces.stop(task, label=composite_key)
        await self._wait_result_recorded(watcher)
        self._broadcast_status()

    async def start_manual_recording(self, composite_key: str) -> dict:
        """수동으로 특정 채널의 녹화를 시작한다."""
        task = self._channels.get(composite_key)
        if task is None:
            # 미등록 채널 처리: 레거시 호환 (Chzzk 채널로 처리)
            platform, channel_id = self.parse_composite_key(composite_key)
            task = ChannelTask(
                channel_id=channel_id,
                platform=platform,
                auto_record=False,
            )
            self._channels[composite_key] = task

        if task.is_recording:
            return {**self._recording_status(task), "error": "이미 녹화 중입니다."}

        task.retry_count = 0
        # 자동 감지가 이미 준비 중이면 또 조회하지 않고 그 결과를 함께 기다린다.
        if not task.is_starting:
            # 수동 녹화 시에도 상태 정보 업데이트 시도
            try:
                engine = self._get_engine(task.platform)
                status = await engine.check_live_status(task.channel_id)
                task.channel_name = status.get("channel_name")
                task.title = status.get("title")
                if task.platform == Platform.X_SPACES:
                    task._current_space_id = status.get("space_id")
            except Exception as e:
                logger.warning(f"[{composite_key}] 수동 녹화 전 상태 조회 실패: {e}")

        await self._start_recording(composite_key)
        await self._confirm_recording(task)

        result = self._recording_status(task)
        if task.record_error or not (task.is_recording or result.get("file_size_bytes")):
            cancelled = task.start_task is not None and task.start_task.cancelled()
            result["error"] = task.record_error or (
                "녹화를 준비하는 중에 중지했습니다." if cancelled else "녹화를 시작하지 못했습니다."
            )
            # 방송 중이 아닌 채널에는 다시 시도할 일이 없으므로 오류 표시를 남겨 두지 않는다.
            if not task.is_live:
                task.clear_record_error()
                self._broadcast_status()
        elif task.platform == Platform.X_SPACES:
            result["message"] = "Spaces 녹화 시작됨."
        return result

    def _recording_status(self, task: ChannelTask) -> dict:
        """채널의 녹화 상태. 녹화한 적이 없으면 빈 딕셔너리."""
        if task.spaces_process is not None:
            return self._spaces.get_status(task)
        return task.pipeline.get_status() if task.pipeline is not None else {}

    async def _confirm_recording(self, task: ChannelTask) -> None:
        """첫 데이터가 들어오거나 녹화기가 바로 죽는지 잠깐 지켜본다.

        녹화기가 뜬 것만으로 성공이라고 답하면, 접근이 거부돼 곧바로 끝난 경우에도
        화면에는 녹화를 시작했다고 나온다.
        """
        for _ in range(self._CONFIRM_TIMEOUT * 2):
            if not task.is_recording or self._recording_status(task).get("file_size_bytes"):
                return
            await asyncio.sleep(0.5)

    async def stop_manual_recording(self, composite_key: str) -> dict:
        """수동으로 특정 채널의 녹화를 중지한다."""
        task = self._channels.get(composite_key)
        if task is None:
            return {"error": "녹화 중인 채널이 아닙니다."}

        task.clear_record_error()  # 끊긴 녹화를 자동으로 다시 시작하지 않게 한다.
        if task.is_starting:
            await self._stop_recording(composite_key)
            return {"message": "녹화 준비를 취소했습니다."}

        if task.platform == Platform.X_SPACES:
            await self._stop_recording(composite_key)
            return {"message": "Spaces 녹화 중지됨."}

        pipe = task.pipeline
        if pipe is None:
            return {"error": "녹화 중인 채널이 아닙니다."}

        await self._stop_recording(composite_key)
        return pipe.get_status()

    async def stop_all_recordings(self) -> dict:
        """현재 진행 중인 모든 채널의 녹화를 중지한다."""
        stopped_count = 0
        targets: list[str] = []
        for composite_key, task in self._channels.items():
            active = task.is_starting or task.is_recording
            # 끊긴 뒤 다시 시작하기를 기다리는 채널도 멈춰야 잠시 뒤 저절로 녹화되지 않는다.
            if active or task.recording_broke_off:
                task.clear_record_error()
                targets.append(composite_key)
                stopped_count += active
        await self._stop_many(targets)

        return {"stopped_count": stopped_count, "message": f"{stopped_count}개의 채널 녹화를 중지했습니다."}

    def active_files(self) -> list[str]:
        """지금 쓰고 있는 영상과 채팅 파일들."""
        files: list[str] = []
        for task in self._channels.values():
            pipe = task.pipeline
            if pipe is not None and pipe.output_path and pipe.state in (
                RecordingState.RECORDING, RecordingState.STOPPING
            ):
                files.append(pipe.output_path)
            if task.chat_archiver is not None:
                files.append(str(task.chat_archiver.output_path))
        return files

    def get_all_status(self) -> list[dict]:
        """모든 채널의 상태를 반환한다."""
        result: list[dict] = []
        for composite_key, task in self._channels.items():
            status: dict = {
                "composite_key": composite_key,
                "platform": task.platform.value,
                "channel_id": task.channel_id,
                "auto_record": task.auto_record,
                "is_live": task.is_live,
                "recording": None,
                "chat_archiving": None,
                "channel_name": task.channel_name,
                "title": task.title,
                "category": task.category,
                "viewer_count": task.viewer_count,
                "thumbnail_url": task.thumbnail_url,
                "profile_image_url": task.profile_image_url,
                "tags": getattr(task, "tags", []),
                "last_error": getattr(task, "last_error", None),
            }
            pipe = task.pipeline
            if pipe is not None:
                status["recording"] = pipe.get_status()

            if task.spaces_process is not None:
                status["recording"] = self._spaces.get_status(task)

            # X Spaces URL 캡처 정보
            if task.platform == Platform.X_SPACES:
                status["master_url"] = task.master_url
                status["master_url_captured_at"] = task.master_url_captured_at
                status["master_url_file"] = task.master_url_file
                status["captured_m3u8_url"] = task.captured_m3u8_url
                status["captured_m3u8_at"] = task.captured_m3u8_at

            archiver = task.chat_archiver
            if archiver is not None:
                status["chat_archiving"] = archiver.get_status()

            result.append(status)
        return result

    # ── 라이브 이력 관리 ─────────────────────────────────────

    def _save_live_history(
        self, composite_key: str, task: ChannelTask, pipe_status: dict, channel_name: str
    ) -> None:
        """라이브 녹화 완료 이력을 저장한다.

        기존 JSON 구현은 매번 전체 파일을 읽고 다시 썼기 때문에 이력이 쌓일수록
        녹화 종료 처리가 느려졌다. 지금은 INSERT 한 번이다.
        """
        try:
            self._history_repo.add_session({
                "composite_key": composite_key,
                "platform": task.platform.value,
                "channel_id": task.channel_id,
                # 방송이 끝난 뒤에는 플랫폼이 채널명을 주지 않기도 해서 시작할 때의 이름을 쓴다.
                "channel_name": channel_name,
                "started_at": pipe_status.get("start_time"),
                "ended_at": datetime.now().isoformat(),
                "duration_seconds": pipe_status.get("duration_seconds", 0),
                "file_size_bytes": pipe_status.get("file_size_bytes", 0),
                "output_path": pipe_status.get("output_path"),
            })
            logger.debug(f"[{composite_key}] 라이브 이력 저장 완료.")
        except Exception as e:
            logger.error(f"[{composite_key}] 라이브 이력 저장 실패: {e}")

    def get_live_history(self) -> list[dict]:
        """저장된 라이브 녹화 이력을 반환한다."""
        try:
            return self._history_repo.list_sessions()
        except Exception as e:
            logger.error(f"라이브 이력 조회 실패: {e}")
            return []

    def get_live_detections(self) -> dict[str, int]:
        """채널별 라이브 감지 횟수를 반환한다 (최근 30일 기준, 하루 1회 카운트).

        Returns:
            { composite_key: 최근 30일 내 감지된 날짜 수 }
        """
        try:
            return self._history_repo.detection_counts(days=30)
        except Exception as e:
            logger.error(f"라이브 감지 통계 조회 실패: {e}")
            return {}
