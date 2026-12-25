"""
Rookery: 감시 채널 런타임 상태

ChannelTask는 채널 하나의 "지금 상태"를 담는다.
영속 필드(채널 ID, 자동 녹화, 태그, 캡처 URL)는 저장소에도 남지만,
파이프라인 핸들이나 감시 태스크 같은 런타임 전용 필드는 여기에만 있다.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from app.engine.base import Platform
from app.engine.chat import ChatArchiver
from app.engine.pipeline import RecordingState, YtdlpLivePipeline
from app.engine.pipeline.meter import TransferMeter


@dataclass
class ChannelTask:
    """감시 대상 채널 정보."""

    channel_id: str
    platform: Platform = Platform.CHZZK
    auto_record: bool = True
    pipeline: Optional[YtdlpLivePipeline] = field(default=None, repr=False)
    chat_archiver: Optional[ChatArchiver] = field(default=None, repr=False)
    monitor_task: Optional[asyncio.Task] = field(default=None, repr=False)
    is_live: bool = False
    channel_name: Optional[str] = None
    title: Optional[str] = None
    category: Optional[str] = None
    viewer_count: int = 0
    thumbnail_url: Optional[str] = None
    profile_image_url: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    last_error: Optional[str] = None
    # 녹화 준비(방송 주소 추출 등)를 진행 중인 태스크. 준비는 10초 넘게 걸릴 수 있다.
    start_task: Optional[asyncio.Task] = field(default=None, repr=False)
    # 지금 녹화가 끝나면 이력과 알림을 남기는 태스크.
    watch_task: Optional[asyncio.Task] = field(default=None, repr=False)
    # 녹화가 실패한 이유. last_error는 조회할 때마다 새로 정해지므로 따로 들고 있는다.
    record_error: Optional[str] = None
    # 끊긴 녹화를 다시 시작하려고 연달아 시도한 횟수.
    retry_count: int = 0
    # 재시도를 모두 써서 이 방송의 자동 녹화를 포기했는지.
    recording_gave_up: bool = False
    # X Spaces 전용
    spaces_process: Optional[asyncio.subprocess.Process] = field(default=None, repr=False)
    spaces_output_path: Optional[str] = None
    spaces_started_at: Optional[datetime] = None
    spaces_meter: TransferMeter = field(default_factory=TransferMeter, repr=False)
    spaces_stopping: bool = False
    # 중지를 요청하지 않았는데 yt-dlp가 스스로 끝났는지.
    spaces_ended: bool = False
    _current_space_id: Optional[str] = None
    # X Spaces 전용: 라이브 중 캡처한 dynamic m3u8 URL
    captured_m3u8_url: Optional[str] = None
    captured_m3u8_at: Optional[str] = None
    # X Spaces 전용: master_playlist.m3u8 (안정적, 종료 후 ~30일 유효)
    master_url: Optional[str] = None
    master_url_captured_at: Optional[str] = None
    # X Spaces 전용: master URL이 저장된 .txt 파일 경로 (녹화 실패 시 백업용)
    master_url_file: Optional[str] = None

    # ── 파생 상태 ────────────────────────────────────────

    @property
    def display_name(self) -> str:
        """UI/알림에 쓸 표시 이름."""
        return self.channel_name or self.channel_id

    @property
    def is_recording(self) -> bool:
        """지금 녹화 중인지 (파이프라인 또는 Spaces 프로세스)."""
        if self.spaces_process is not None:
            return True
        return (
            self.pipeline is not None
            and self.pipeline.state == RecordingState.RECORDING
        )

    @property
    def is_starting(self) -> bool:
        """녹화를 준비하는 중인지."""
        return self.start_task is not None and not self.start_task.done()

    @property
    def recording_broke_off(self) -> bool:
        """중지를 요청하지 않았는데 녹화가 끝났거나 시작하지 못했는지."""
        if self.record_error is not None:
            return True
        if self.platform == Platform.X_SPACES:
            return self.spaces_ended
        return self.pipeline is not None and self.pipeline.state in (
            RecordingState.ERROR,
            RecordingState.COMPLETED,
        )

    @property
    def recorded_seconds(self) -> float:
        """마지막 녹화에서 실제로 데이터가 들어온 시간."""
        if self.platform == Platform.X_SPACES:
            return self.spaces_meter.active_seconds
        return self.pipeline.active_seconds if self.pipeline is not None else 0.0

    def fail_recording(self, reason: str) -> None:
        """녹화 실패 이유를 남긴다. 다음 녹화가 시작되거나 방송이 끝날 때까지 화면에 보인다."""
        self.record_error = reason
        self.last_error = reason

    def clear_record_error(self) -> None:
        """녹화가 다시 정상이 됐을 때 실패 표시를 지운다."""
        self.record_error = None
        self.recording_gave_up = False
        self.last_error = None

    def clear_space_capture(self) -> None:
        """Space가 끝났을 때 캡처 상태를 초기화한다 (다음 Space 준비)."""
        self.master_url = None
        self.master_url_captured_at = None
        self.captured_m3u8_url = None
        self.captured_m3u8_at = None
        self.master_url_file = None
        self._current_space_id = None
