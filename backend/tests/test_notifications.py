"""
test_notifications.py
알림 큐의 유실 방지, 재시도, Discord 크기 제한 처리, 종류별 필터링 테스트.

이 계층의 핵심 계약:
    - 전송 채널이 일시적으로 죽어 있어도 알림을 버리지 않는다.
    - 1024자를 넘는 필드 값(예: X Spaces Master URL)도 유실 없이 전달한다.
    - notify()는 절대 예외를 던지지 않고 블록되지 않는다.
"""

import asyncio
import time

import pytest

from app.core.config import get_settings
from app.store.repositories import NotificationRepository
from app.services.notifications import (
    MAX_ATTEMPTS,
    MAX_FIELD_VALUE,
    DeliveryResult,
    EmbedPayload,
    Notification,
    NotificationKind,
    NotificationService,
    _kind_enabled,
    build_payload,
    truncate,
)


@pytest.fixture
def settings_reset():
    """설정 싱글턴을 테스트 기본값으로 되돌린다."""
    settings = get_settings()
    saved = (
        settings.discord_notify_events,
        settings.discord_mention_events,
        settings.discord_mention_target,
        settings.discord_notify_ttl,
        settings.discord_webhook_url,
    )
    settings.discord_notify_events = "all"
    settings.discord_mention_events = ""
    settings.discord_mention_target = "@here"
    settings.discord_notify_ttl = 3600
    settings.discord_webhook_url = None
    yield settings
    (
        settings.discord_notify_events,
        settings.discord_mention_events,
        settings.discord_mention_target,
        settings.discord_notify_ttl,
        settings.discord_webhook_url,
    ) = saved


class FakeTransport:
    """테스트용 전송 채널. 가용 여부와 반환 결과를 직접 제어한다."""

    name = "fake"

    def __init__(self, available: bool = True, result: DeliveryResult = DeliveryResult.DELIVERED):
        self.available = available
        self.result = result
        self.sent: list[EmbedPayload] = []

    def is_configured(self) -> bool:
        return True

    def is_available(self) -> bool:
        return self.available

    async def send(self, payload: EmbedPayload) -> DeliveryResult:
        if self.result is DeliveryResult.DELIVERED:
            self.sent.append(payload)
        return self.result


async def _wait_until(predicate, timeout: float = 2.0) -> bool:
    """조건이 참이 될 때까지 폴링한다."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return predicate()


# ── 크기 제한 처리 ───────────────────────────────────────


class TestPayloadLimits:
    def test_truncate_keeps_short_text(self):
        assert truncate("짧은 텍스트", 100) == "짧은 텍스트"

    def test_truncate_cuts_long_text(self):
        result = truncate("a" * 500, 100)
        assert len(result) == 100
        assert result.endswith("…")

    def test_long_field_is_split_not_dropped(self):
        """Master URL처럼 긴 값은 잘리지 않고 여러 필드로 나뉘어야 한다."""
        long_url = "https://prod-fastly.video.pscp.tv/" + ("x" * 3000)
        note = Notification(
            kind=NotificationKind.SPACE_DETECTED,
            title="🎙️ X Spaces 감지",
            fields={"Master URL": long_url},
        )

        payload = build_payload(note, mention=None)

        assert len(payload.fields) > 1, "긴 값이 분할되지 않았습니다."
        assert all(len(value) <= MAX_FIELD_VALUE for _, value in payload.fields)
        # 분할된 조각을 이으면 원본이 복원되어야 한다.
        assert "".join(value for _, value in payload.fields) == long_url

    def test_title_and_description_are_capped(self):
        note = Notification(
            kind=NotificationKind.SYSTEM,
            title="t" * 500,
            description="d" * 9000,
        )
        payload = build_payload(note, mention=None)

        assert len(payload.title) <= 256
        assert len(payload.description) <= 4096

    def test_field_count_is_capped(self):
        note = Notification(
            kind=NotificationKind.SYSTEM,
            title="많은 필드",
            fields={f"필드{i}": "값" for i in range(40)},
        )
        payload = build_payload(note, mention=None)
        assert len(payload.fields) <= 25


# ── 종류별 필터링 ────────────────────────────────────────


class TestKindFiltering:
    def test_all_allows_everything(self):
        assert _kind_enabled("all", NotificationKind.LIVE_DETECTED) is True

    def test_none_blocks_everything(self):
        assert _kind_enabled("none", NotificationKind.LIVE_DETECTED) is False

    def test_csv_selects_listed_kinds(self):
        csv = "live_detected,recording_failed"
        assert _kind_enabled(csv, NotificationKind.LIVE_DETECTED) is True
        assert _kind_enabled(csv, NotificationKind.VOD_COMPLETED) is False

    def test_empty_uses_default(self):
        """알림 종류는 기본 전체 ON, 멘션은 기본 전체 OFF."""
        assert _kind_enabled("", NotificationKind.SYSTEM, default_all=True) is True
        assert _kind_enabled("", NotificationKind.SYSTEM, default_all=False) is False


# ── 큐 동작 ─────────────────────────────────────────────


@pytest.mark.asyncio
class TestNotificationService:
    async def test_delivers_when_transport_available(self, settings_reset):
        service = NotificationService()
        transport = FakeTransport(available=True)
        service.register(transport)
        await service.start()

        try:
            service.notify(NotificationKind.RECORDING_STARTED, "🎬 녹화 시작")
            assert await _wait_until(lambda: len(transport.sent) == 1)
            assert transport.sent[0].title == "🎬 녹화 시작"
        finally:
            await service.stop(drain_timeout=0)

    async def test_notify_does_not_block(self, settings_reset):
        """호출부가 Discord 응답을 기다리지 않아야 한다."""
        service = NotificationService()
        service.register(FakeTransport(available=True))
        await service.start()

        try:
            started = time.monotonic()
            for i in range(50):
                service.notify(NotificationKind.SYSTEM, f"알림 {i}")
            assert time.monotonic() - started < 0.1
        finally:
            await service.stop(drain_timeout=0)

    async def test_unavailable_transport_does_not_drop(self, settings_reset):
        """봇 재연결 중에 발생한 알림은 버려지지 않고 대기해야 한다."""
        service = NotificationService()
        transport = FakeTransport(available=False)
        service.register(transport)
        await service.start()

        try:
            service.notify(NotificationKind.LIVE_DETECTED, "🔴 방송 시작")
            await asyncio.sleep(0.2)

            assert transport.sent == []
            assert service.get_stats()["pending"] == 1
            assert service.get_stats()["dropped"] == 0

            # 연결이 복구되면 대기 중이던 알림이 전송된다.
            # (프로덕션에선 5초 뒤 재시도하지만 테스트에선 즉시 앞당긴다.)
            transport.available = True
            for note in service._pending:
                note.next_attempt_at = 0.0
            service.wake()
            assert await _wait_until(lambda: len(transport.sent) == 1)
        finally:
            await service.stop(drain_timeout=0)

    async def test_permanent_failure_is_dropped(self, settings_reset):
        service = NotificationService()
        service.register(FakeTransport(available=True, result=DeliveryResult.PERMANENT_FAIL))
        await service.start()

        try:
            service.notify(NotificationKind.SYSTEM, "권한 없음")
            assert await _wait_until(lambda: service.get_stats()["dropped"] == 1)
            assert service.get_stats()["pending"] == 0
        finally:
            await service.stop(drain_timeout=0)

    async def test_no_transport_means_no_queue_growth(self, settings_reset):
        """Discord를 아예 설정하지 않은 사용자에게서 큐가 무한히 자라면 안 된다."""
        service = NotificationService()
        await service.start()

        try:
            for i in range(10):
                service.notify(NotificationKind.SYSTEM, f"알림 {i}")
            assert service.get_stats()["pending"] == 0
        finally:
            await service.stop(drain_timeout=0)

    async def test_disabled_kind_is_not_queued(self, settings_reset):
        settings_reset.discord_notify_events = "recording_failed"
        service = NotificationService()
        transport = FakeTransport(available=False)
        service.register(transport)
        await service.start()

        try:
            service.notify(NotificationKind.LIVE_DETECTED, "무시되어야 함")
            service.notify(NotificationKind.RECORDING_FAILED, "전송되어야 함")
            await asyncio.sleep(0.1)
            assert service.get_stats()["pending"] == 1
        finally:
            await service.stop(drain_timeout=0)

    async def test_mention_applied_only_to_selected_kinds(self, settings_reset):
        settings_reset.discord_mention_events = "recording_failed"
        service = NotificationService()
        transport = FakeTransport(available=True)
        service.register(transport)
        await service.start()

        try:
            service.notify(NotificationKind.RECORDING_FAILED, "❌ 실패")
            service.notify(NotificationKind.SYSTEM, "일반")
            assert await _wait_until(lambda: len(transport.sent) == 2)

            by_title = {p.title: p for p in transport.sent}
            assert by_title["❌ 실패"].mention == "@here"
            assert by_title["일반"].mention is None
        finally:
            await service.stop(drain_timeout=0)

    async def test_pending_survives_restart(self, settings_reset):
        """앱이 재시작돼도 미전송 알림이 이어서 전송되어야 한다."""
        service = NotificationService()
        service.register(FakeTransport(available=False))
        await service.start()
        service.notify(NotificationKind.RECORDING_COMPLETED, "⏹ 녹화 완료")
        await asyncio.sleep(0.1)
        await service.stop(drain_timeout=0)

        assert len(NotificationRepository().list_all()) == 1

        # 새 인스턴스 = 앱 재시작
        revived = NotificationService()
        transport = FakeTransport(available=True)
        revived.register(transport)
        await revived.start()

        try:
            assert await _wait_until(lambda: len(transport.sent) == 1)
            assert transport.sent[0].title == "⏹ 녹화 완료"
        finally:
            await revived.stop(drain_timeout=0)

    async def test_expired_notifications_are_discarded(self, settings_reset):
        """TTL이 지난 알림은 뒷북이 되므로 전송하지 않는다."""
        settings_reset.discord_notify_ttl = 60
        service = NotificationService()
        transport = FakeTransport(available=True)
        service.register(transport)

        stale = Notification(
            kind=NotificationKind.LIVE_DETECTED,
            title="오래된 알림",
            created_at=time.time() - 3600,
        )
        service._pending.append(stale)
        await service.start()

        try:
            await asyncio.sleep(0.2)
            assert transport.sent == []
            assert service.get_stats()["expired"] == 1
        finally:
            await service.stop(drain_timeout=0)


# ── 종료 시점 ────────────────────────────────────────────


class SlowTransport(FakeTransport):
    """전송에 시간이 걸리는 채널."""

    def __init__(self, delay: float, ignores_cancel: bool = False):
        super().__init__()
        self.delay = delay
        self.ignores_cancel = ignores_cancel
        self.started = 0

    async def send(self, payload: EmbedPayload) -> DeliveryResult:
        self.started += 1
        deadline = time.monotonic() + self.delay
        while (left := deadline - time.monotonic()) > 0:
            try:
                await asyncio.sleep(left)
            except asyncio.CancelledError:
                if not self.ignores_cancel:
                    raise
        return await super().send(payload)


@pytest.mark.asyncio
class TestShutdown:
    """종료하면서 발생한 알림은 보내거나, 못 보내면 다음 실행까지 보관해야 한다."""

    async def _stop_while_sending(self, transport: SlowTransport, titles, **stop_args) -> float:
        service = NotificationService()
        service.register(transport)
        await service.start()
        for title in titles:
            service.notify(NotificationKind.RECORDING_COMPLETED, title)
        assert await _wait_until(lambda: transport.started == 1)

        started = time.monotonic()
        await service.stop(**stop_args)
        return time.monotonic() - started

    @staticmethod
    def _kept() -> list[str]:
        return [note["title"] for note in NotificationRepository().list_all()]

    @pytest.mark.parametrize("titles", [["하나"], ["하나", "둘", "셋"]])
    async def test_waits_for_the_notification_being_sent(self, settings_reset, titles):
        transport = SlowTransport(delay=0.2)

        await self._stop_while_sending(transport, titles)

        assert [p.title for p in transport.sent] == titles
        assert self._kept() == []

    @pytest.mark.parametrize("drain_timeout", [0, 0.2])
    async def test_keeps_what_could_not_be_sent_in_time(self, settings_reset, drain_timeout):
        transport = SlowTransport(delay=30)

        elapsed = await self._stop_while_sending(
            transport, ["하나", "둘"], drain_timeout=drain_timeout
        )

        assert elapsed < drain_timeout + 1
        assert sorted(self._kept()) == ["둘", "하나"]

        revived = NotificationService()
        working = FakeTransport()
        revived.register(working)
        await revived.start()
        try:
            assert await _wait_until(lambda: len(working.sent) == 2)
        finally:
            await revived.stop(drain_timeout=0)

    async def test_transport_ignoring_cancellation_does_not_block_shutdown(
        self, settings_reset, monkeypatch
    ):
        import app.services.notifications as notifications

        monkeypatch.setattr(notifications, "CANCEL_TIMEOUT", 0.2, raising=False)
        transport = SlowTransport(delay=1.5, ignores_cancel=True)

        elapsed = await self._stop_while_sending(transport, ["하나"], drain_timeout=0.1)

        assert elapsed < 1
        assert self._kept() == ["하나"]

    async def test_kept_even_if_killed_while_waiting(self, settings_reset):
        """콘솔 창을 닫으면 Windows가 5초 뒤 프로세스를 끝낸다. 다 기다린 뒤에 저장하면 늦다."""
        service = NotificationService()
        transport = SlowTransport(delay=0.6)
        service.register(transport)
        await service.start()
        service.notify(NotificationKind.RECORDING_COMPLETED, "하나")
        assert await _wait_until(lambda: transport.started == 1)
        service.notify(NotificationKind.RECORDING_COMPLETED, "둘")

        stopping = asyncio.create_task(service.stop())
        assert await _wait_until(lambda: sorted(self._kept()) == ["둘", "하나"])
        # 보낸 알림은 바로 빠져야 그 뒤에 프로세스가 끝나도 다음 실행에서 또 보내지 않는다.
        assert await _wait_until(lambda: self._kept() == ["둘"])
        assert not stopping.done()

        await stopping
        assert self._kept() == []

    async def test_cancelled_stop_still_keeps_them(self, settings_reset):
        """종료 처리가 도중에 취소돼도 워커를 멈추고 보관까지 마쳐야 한다."""
        service = NotificationService()
        transport = SlowTransport(delay=30)
        service.register(transport)
        await service.start()
        service.notify(NotificationKind.RECORDING_COMPLETED, "하나")
        assert await _wait_until(lambda: transport.started == 1)
        service.notify(NotificationKind.RECORDING_COMPLETED, "둘")

        stopping = asyncio.create_task(service.stop())
        await asyncio.sleep(0.05)
        stopping.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopping

        assert sorted(self._kept()) == ["둘", "하나"]
        # 워커가 살아 있으면 되돌린 알림을 바로 한 번 더 보낸다.
        assert service._worker_task.done()

    async def test_stop_without_a_running_worker_returns_immediately(self, settings_reset):
        service = NotificationService()
        service.register(FakeTransport())
        service.notify(NotificationKind.RECORDING_COMPLETED, "하나")

        started = time.monotonic()
        await service.stop()

        assert time.monotonic() - started < 1
        assert self._kept() == ["하나"]


# ── 채널 하나는 죽어 있고 다른 하나는 재접속 중일 때 ───────────


@pytest.mark.asyncio
class TestWaitingForReconnect:
    @staticmethod
    def _skip_backoff(service: NotificationService) -> None:
        for note in service._pending:
            note.next_attempt_at = 0.0
        service._wake.set()

    @pytest.mark.parametrize("result", [DeliveryResult.PERMANENT_FAIL, DeliveryResult.RETRY])
    async def test_dead_webhook_does_not_drop_what_the_bot_can_send_later(
        self, settings_reset, result
    ):
        service = NotificationService()
        bot = FakeTransport(available=False)
        webhook = FakeTransport(result=result)
        service.register(bot)
        service.register(webhook)
        await service.start()

        try:
            service.notify(NotificationKind.RECORDING_STARTED, "🎬 녹화 시작")
            # 재시도 횟수를 다 써도 봇이 돌아올 때까지는 버리지 않는다.
            for _ in range(MAX_ATTEMPTS + 3):
                assert await _wait_until(
                    lambda: any(n.next_attempt_at > time.time() for n in service._pending)
                )
                self._skip_backoff(service)
                await asyncio.sleep(0.02)
            assert service.get_stats()["dropped"] == 0

            bot.available = True
            service.wake()

            assert await _wait_until(lambda: len(bot.sent) == 1)
            assert service.get_stats()["pending"] == 0
        finally:
            await service.stop(drain_timeout=0)

    async def test_dead_webhook_is_not_called_repeatedly_while_waiting(self, settings_reset):
        service = NotificationService()
        service.register(FakeTransport(available=False))
        service.register(FakeTransport(result=DeliveryResult.PERMANENT_FAIL))
        await service.start()

        try:
            service.notify(NotificationKind.RECORDING_STARTED, "🎬 녹화 시작")
            delays = []
            for _ in range(MAX_ATTEMPTS + 2):
                assert await _wait_until(
                    lambda: any(n.next_attempt_at > time.time() for n in service._pending)
                )
                delays.append(service._pending[0].next_attempt_at - time.time())
                self._skip_backoff(service)
                await asyncio.sleep(0.02)

            assert delays[0] > 1
            assert delays[3] > delays[0] * 2
            assert min(delays[-2:]) > 200
        finally:
            await service.stop(drain_timeout=0)

    async def test_bot_that_disconnects_while_sending(self, settings_reset):
        """연결 확인과 전송 사이에 끊기면 봇의 send()가 UNAVAILABLE을 돌려준다."""
        service = NotificationService()
        bot = FakeTransport(result=DeliveryResult.UNAVAILABLE)
        service.register(bot)
        service.register(FakeTransport(result=DeliveryResult.PERMANENT_FAIL))
        await service.start()

        try:
            service.notify(NotificationKind.RECORDING_STARTED, "🎬 녹화 시작")
            assert await _wait_until(
                lambda: any(n.next_attempt_at > time.time() for n in service._pending)
            )

            bot.result = DeliveryResult.DELIVERED
            service.wake()
            assert await _wait_until(lambda: len(bot.sent) == 1)
        finally:
            await service.stop(drain_timeout=0)

    async def test_waiting_does_not_use_up_attempts(self, settings_reset):
        """재시도를 여러 번 한 알림도 재접속을 기다리는 동안에는 버리지 않는다."""
        service = NotificationService()
        service.register(FakeTransport(available=False))
        note = Notification(
            kind=NotificationKind.SYSTEM, title="t", attempts=MAX_ATTEMPTS
        )
        service._pending.append(note)
        await service.start()

        try:
            assert await _wait_until(lambda: note.next_attempt_at > time.time())
            assert service.get_stats()["dropped"] == 0
            assert note.attempts == MAX_ATTEMPTS
        finally:
            await service.stop(drain_timeout=0)

    async def test_failures_without_a_waiting_channel_still_give_up(self, settings_reset):
        """기다릴 채널이 없으면 지금처럼 정해진 횟수만 재시도한다."""
        service = NotificationService()
        service.register(FakeTransport(result=DeliveryResult.RETRY))
        await service.start()

        try:
            service.notify(NotificationKind.SYSTEM, "t")
            for _ in range(MAX_ATTEMPTS + 1):
                await _wait_until(
                    lambda: any(n.next_attempt_at > time.time() for n in service._pending), 0.3
                )
                self._skip_backoff(service)
                await asyncio.sleep(0.02)
            assert await _wait_until(lambda: service.get_stats()["dropped"] == 1)
        finally:
            await service.stop(drain_timeout=0)

    async def test_unexpected_error_does_not_lose_the_notification(self, settings_reset):
        class BrokenOnce(FakeTransport):
            calls = 0

            def is_configured(self) -> bool:
                self.calls += 1
                # 첫 번째는 notify()가 부르는 확인이다.
                if self.calls == 2:
                    raise RuntimeError("의도적 실패")
                return True

        service = NotificationService()
        transport = BrokenOnce()
        service.register(transport)
        await service.start()

        try:
            service.notify(NotificationKind.SYSTEM, "t")
            assert await _wait_until(
                lambda: any(n.next_attempt_at > time.time() for n in service._pending)
            )
            self._skip_backoff(service)
            assert await _wait_until(lambda: len(transport.sent) == 1)
        finally:
            await service.stop(drain_timeout=0)
