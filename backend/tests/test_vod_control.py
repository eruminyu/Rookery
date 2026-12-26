"""VOD 다운로드의 취소·대기·종료·이력 테스트.

취소와 종료 문제는 스레드와 하위 프로세스가 실제로 돌아야 드러나므로, 사이트 정보만
가짜로 바꾸고 다운로드는 진짜 yt-dlp로 로컬 서버에서 받는다.
"""

import asyncio
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import yt_dlp

from app.core.config import get_settings
from app.engine import vod_worker
from app.engine.vod import VodDownloadState, VodDownloadTask, VodEngine
from app.engine.vod_worker import DownloadSlots, ProcessGroup, run_in_worker
from app.services.notifications import NotificationKind
from app.store.repositories import VodRepository

State = VodDownloadState
URL = "https://example.com/watch/1"
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


async def _wait_until(condition, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "기다리던 상태가 되지 않았습니다."
        await asyncio.sleep(0.01)


async def _start(engine: VodEngine, url: str = URL) -> VodDownloadTask:
    task_id = await engine.download(url)
    return engine._tasks[task_id]


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    settings = get_settings()
    settings.download_dir = str(tmp_path / "vod")
    settings.split_download_dirs = False
    settings.keep_download_parts = False
    settings.vod_max_concurrent = 3
    monkeypatch.setattr(type(settings), "resolve_ffmpeg_path", lambda self: "ffmpeg")
    monkeypatch.setattr(vod_worker, "_LIMIT_RECHECK", 0.02)
    return settings


@pytest.fixture
def slow_video():
    """끝나지 않는 영상을 조금씩 내려주는 서버. 확장자를 .m3u8로 바꾸면 조각으로 나눠 준다."""
    closing = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.endswith((".m3u8", ".ts")):
                body = b"x" * 2000
                if self.path.endswith(".m3u8"):
                    body = b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n"
                    body += b"".join(b"#EXTINF:1,\n%d.ts\n" % n for n in range(5000))
                    body += b"#EXT-X-ENDLIST\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(50_000_000))
            self.end_headers()
            try:
                while not closing.wait(0.01):
                    self.wfile.write(b"x" * 2000)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/video.mp4"
    closing.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def site(monkeypatch):
    """yt-dlp가 사이트에서 알아낼 정보를 정한다. download를 주면 받는 동작까지 바꾼다."""

    def install(info=None, download=None, seen=None):
        meta = {
            "id": "1", "title": "영상", "uploader": "채널", "ext": "mp4",
            "extractor": "test", "extractor_key": "Test", "webpage_url": URL,
            **(info or {}),
        }

        def extract_info(ydl, url, download_=True, **kwargs):
            wants_download = kwargs.get("download", download_)
            if seen is not None:
                seen.append((url, dict(ydl.params)))
            if not wants_download:
                return dict(meta)
            if download is not None:
                return download(ydl)
            return ydl.process_ie_result(dict(meta), download=True)

        monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", extract_info)

    return install


def _saved_states() -> dict[str, str]:
    return {r["task_id"]: r["state"] for r in VodRepository().list_all()}


@pytest.mark.asyncio
class TestDownloadSlots:
    async def test_raised_limit_applies_to_waiting_downloads(self):
        """동시 개수를 늘려도 재시작하기 전에는 적용되지 않았다."""
        limit = 1
        slots = DownloadSlots(lambda: limit)
        entered = []
        release = asyncio.Event()

        async def hold(name):
            async with slots:
                entered.append(name)
                await release.wait()

        tasks = [asyncio.create_task(hold(name)) for name in "abc"]
        await asyncio.sleep(0.05)
        assert entered == ["a"]

        limit = 2
        await _wait_until(lambda: len(entered) == 2)
        assert entered == ["a", "b"]
        assert slots.locked()

        release.set()
        await asyncio.gather(*tasks)
        assert entered == ["a", "b", "c"]
        assert not slots.locked()

    async def test_cancelled_waiter_does_not_use_up_a_slot(self):
        slots = DownloadSlots(lambda: 1)
        await slots.__aenter__()
        waiting = asyncio.create_task(slots.__aenter__())
        await asyncio.sleep(0)

        # 자리가 넘어간 것과 같은 순간에 취소된다.
        await slots.__aexit__(None, None, None)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting

        await asyncio.wait_for(slots.__aenter__(), timeout=1)


@pytest.mark.asyncio
class TestWorker:
    async def test_worker_does_not_keep_the_app_alive(self):
        """asyncio.to_thread의 스레드는 끝날 때까지 파이썬 종료를 막는다."""
        assert await run_in_worker(lambda: threading.current_thread().daemon) is True

    async def test_error_reaches_the_caller(self):
        def fail():
            raise ValueError("이유")

        with pytest.raises(ValueError, match="이유"):
            await run_in_worker(fail)

    async def test_programs_started_by_ytdlp_can_be_stopped(self):
        group = ProcessGroup()
        started = []

        def convert():
            process = yt_dlp.utils.Popen(SLEEPER)
            started.append(process)
            return process.wait()

        running = asyncio.create_task(run_in_worker(convert, group))
        await _wait_until(lambda: started)
        group.kill_all()

        assert await asyncio.wait_for(running, timeout=5) != 0

    async def test_program_started_after_the_stop_request_is_ended(self):
        group = ProcessGroup()
        group.kill_all()

        code = await asyncio.wait_for(
            run_in_worker(lambda: yt_dlp.utils.Popen(SLEEPER).wait(), group), timeout=5
        )

        assert code != 0


@pytest.mark.asyncio
class TestCancel:
    @pytest.mark.parametrize("fragmented", [False, True])
    async def test_stops_and_removes_the_partial_file(self, site, slow_video, tmp_path, fragmented):
        if fragmented:
            site({"url": slow_video.replace(".mp4", ".m3u8"), "protocol": "m3u8_native"})
        else:
            site({"url": slow_video})
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(lambda: task.downloaded_bytes > 0)
        assert list((tmp_path / "vod").glob("*.part"))

        result = engine.cancel_download(task.task_id)

        assert result["state"] == "cancelling"
        await asyncio.wait_for(task.download_task, timeout=5)
        assert task.state == State.CANCELLED
        assert list((tmp_path / "vod").iterdir()) == []

    async def test_partial_file_is_kept_when_configured(self, site, slow_video, tmp_path, settings):
        settings.keep_download_parts = True
        site({"url": slow_video})
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(lambda: task.downloaded_bytes > 0)

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.CANCELLED
        assert list((tmp_path / "vod").glob("*.part"))

    async def test_finished_file_from_an_earlier_download_survives(self, site, tmp_path):
        """이미 받아 둔 영상을 다시 받다가 취소해도 완성된 파일을 지우면 안 된다."""
        merging = threading.Event()

        def download(ydl):
            for hook in ydl.params["progress_hooks"]:
                hook({"status": "finished", "filename": str(existing)})
            merging.set()
            if yt_dlp.utils.Popen(SLEEPER).wait():
                raise yt_dlp.utils.DownloadError("ERROR: Conversion failed!")

        site({"url": "https://cdn.example.com/a.mp4"}, download=download)
        existing = tmp_path / "vod" / "[채널] 영상 [Test-1].mp4"
        existing.parent.mkdir()
        existing.write_bytes(b"finished earlier")
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(merging.is_set)

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.CANCELLED
        assert existing.read_bytes() == b"finished earlier"

    async def test_works_while_ffmpeg_is_running(self, site):
        """라이브를 받거나 합치는 동안에는 진행률 콜백이 없어 취소가 먹지 않았다."""
        running = threading.Event()

        def download(ydl):
            process = yt_dlp.utils.Popen(SLEEPER)
            running.set()
            if process.wait():
                raise yt_dlp.utils.DownloadError("ERROR: ffmpeg exited with code 1")

        site({"url": "https://cdn.example.com/live.m3u8"}, download=download)
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(running.is_set)

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.CANCELLED
        assert task.retry_count == 0

    async def test_waiting_download_is_cancelled_at_once(self, site, slow_video, settings):
        settings.vod_max_concurrent = 1
        seen = []
        site({"url": slow_video}, seen=seen)
        engine = VodEngine()
        first = await _start(engine)
        await _wait_until(lambda: first.downloaded_bytes > 0)
        second = await _start(engine, URL + "2")
        await asyncio.sleep(0.05)
        assert second.state == State.IDLE

        assert engine.cancel_download(second.task_id)["state"] == "cancelled"

        engine.cancel_download(first.task_id)
        await asyncio.wait_for(asyncio.gather(first.download_task, second.download_task), timeout=5)
        assert second.state == State.CANCELLED
        assert not [url for url, _ in seen if url == URL + "2"]

    async def test_no_further_attempt_after_cancelling_between_retries(self, site, monkeypatch):
        attempts = []

        def fail(ydl):
            attempts.append(1)
            raise yt_dlp.utils.DownloadError("ERROR: timed out")

        site({"url": "https://cdn.example.com/a.mp4"}, download=fail)
        engine = VodEngine()
        resting = asyncio.Event()
        wake = asyncio.Event()

        async def rest(_delay):
            resting.set()
            await wake.wait()

        real_sleep = asyncio.sleep
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", rest)
        task = await _start(engine)
        await asyncio.wait_for(resting.wait(), timeout=5)

        assert engine.cancel_download(task.task_id)["state"] == "cancelled"
        wake.set()
        await asyncio.wait_for(task.download_task, timeout=5)
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", real_sleep)

        assert task.state == State.CANCELLED
        assert task.error_message is None
        assert len(attempts) == 1

    async def test_cancelled_download_can_be_retried_and_cleared(self):
        engine = VodEngine()
        engine._run_download = AsyncMock()
        task = VodDownloadTask(url=URL, output_dir=get_settings().download_dir, state=State.CANCELLED)
        engine._tasks[task.task_id] = task

        new_id = await engine.retry_download(task.task_id)

        assert new_id != task.task_id
        assert engine.clear_completed_tasks()["deleted_count"] == 1
        assert list(engine._tasks) == [new_id]


@pytest.mark.asyncio
class TestPause:
    async def test_pause_between_retries_can_be_resumed(self, site, slow_video, monkeypatch):
        """쉬는 동안 일시정지하면 '다운로드 중'으로 바뀐 채 멈춰 재개할 수 없었다."""
        failures = [yt_dlp.utils.DownloadError("ERROR: timed out")]
        site({"url": slow_video})
        engine = VodEngine()
        real_download = engine._download_with_ytdlp

        async def fail_once(*args):
            if failures:
                raise failures.pop()
            return await real_download(*args)

        monkeypatch.setattr(engine, "_download_with_ytdlp", fail_once)

        async def pause_while_resting(_delay):
            engine.pause_download(task.task_id)

        real_sleep = asyncio.sleep
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", pause_while_resting)
        task = VodDownloadTask(url=URL, output_dir=get_settings().download_dir)
        Path(task.output_dir).mkdir()
        engine._tasks[task.task_id] = task
        task.download_task = asyncio.create_task(engine._run_download(task.task_id))
        while not task.attempting or not task.retry_count:
            await real_sleep(0.01)
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", real_sleep)

        assert task.state == State.PAUSED
        assert "message" in engine.resume_download(task.task_id)
        await _wait_until(lambda: task.downloaded_bytes > 0)

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)


@pytest.mark.asyncio
class TestShutdown:
    async def test_paused_download_does_not_block_the_exit(self, site, slow_video, tmp_path):
        """일시정지한 작업의 스레드가 계속 잠들어 있어 앱이 끝나지 않았다."""
        site({"url": slow_video})
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(lambda: task.downloaded_bytes > 0)
        engine.pause_download(task.task_id)

        started = time.monotonic()
        await engine.shutdown()

        assert time.monotonic() - started < 3
        assert task.download_task.done()
        assert task.state == State.ERROR
        assert "종료" in task.error_message
        # 다시 받을 때 이어지도록 받던 파일은 남긴다.
        assert list((tmp_path / "vod").glob("*.part"))

        restored = VodEngine()._tasks[task.task_id]
        assert restored.state == State.ERROR
        assert "종료" in restored.error_message
        assert restored.title == "[채널] 영상"

    async def test_waiting_and_cancelling_downloads_end_as_expected(self, site, slow_video, settings):
        settings.vod_max_concurrent = 1
        site({"url": slow_video})
        engine = VodEngine()
        first = await _start(engine)
        await _wait_until(lambda: first.downloaded_bytes > 0)
        waiting = await _start(engine, URL + "2")
        assert [Path(path).name for path in engine.active_files()] == ["[채널] 영상 [Test-1].mp4"]
        engine.cancel_download(first.task_id)

        await engine.shutdown()
        assert engine.active_files() == []

        assert first.state == State.CANCELLED
        assert waiting.state == State.ERROR
        assert waiting.download_task.done()
        assert _saved_states() == {waiting.task_id: "error"}

    async def test_unresponsive_download_is_left_behind(self, site):
        """응답 없는 서버를 기다리는 스레드는 끝낼 수 없다. 종료까지 붙잡히면 안 된다."""
        release = threading.Event()
        site({"url": "https://cdn.example.com/a.mp4"}, download=lambda ydl: release.wait(20))
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(lambda: task.expected_part_file)

        started = time.monotonic()
        await engine.shutdown(timeout=0.1)
        release.set()

        assert time.monotonic() - started < 3
        assert task.state == State.ERROR
        assert task.download_task.done()


@pytest.mark.asyncio
class TestHistory:
    async def test_download_cut_off_by_a_crash_is_shown_after_restart(self, site, slow_video):
        site({"url": slow_video})
        engine = VodEngine()
        task = await _start(engine)
        await _wait_until(lambda: task.downloaded_bytes > 0)

        restored = VodEngine()._tasks[task.task_id]

        assert restored.state == State.ERROR
        assert "종료" in restored.error_message
        assert restored.url == URL

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)
        assert _saved_states() == {}

    async def test_cleared_downloads_stay_cleared_after_restart(self):
        """'완료된 작업 정리'가 저장되지 않아 재시작하면 되살아났다."""
        engine = VodEngine()
        for state in (State.COMPLETED, State.ERROR):
            task = VodDownloadTask(url=URL, state=state)
            engine._tasks[task.task_id] = task
        engine._save_history()
        assert len(VodEngine()._tasks) == 2

        engine.clear_completed_tasks()

        assert VodEngine()._tasks == {}

    async def test_message_of_a_failed_attempt_is_gone_after_success(self, site, monkeypatch):
        results = [yt_dlp.utils.DownloadError("ERROR: timed out"), {"requested_downloads": []}]

        def download(ydl):
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        site({"url": "https://cdn.example.com/a.mp4"}, download=download)
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", AsyncMock())
        engine = VodEngine()
        task = await _start(engine)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.COMPLETED
        assert task.error_message is None

    async def test_records_the_path_that_was_actually_written(self, site):
        """라이브는 제목에 시각이 붙어 조회할 때와 받을 때의 이름이 다르다."""
        actual = "C:/vod/[채널] 영상 2026-12-25 12_01 [Test-1].mp4"
        site(
            {"url": "https://cdn.example.com/a.m3u8"},
            download=lambda ydl: {"requested_downloads": [{"filepath": actual}]},
        )
        ready: list[str] = []
        engine = VodEngine(on_file_ready=ready.append)
        task = await _start(engine)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.output_path == actual
        assert ready == [actual]


@pytest.mark.asyncio
class TestAddresses:
    async def test_video_picked_from_a_playlist_downloads_alone(self, site):
        seen = []
        site({"url": "https://cdn.example.com/a.mp4"}, download=lambda ydl: {}, seen=seen)
        engine = VodEngine()
        url = "https://www.youtube.com/watch?v=abc&list=PL123"
        await engine.get_video_info(url)
        task = await _start(engine, url)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert len(seen) == 3
        assert all(params["noplaylist"] is True for _, params in seen)

    async def test_space_page_goes_through_ytdlp_with_the_x_cookie(self, site, settings, tmp_path):
        """페이지 주소를 재생목록으로 읽으려다 항상 실패했다."""
        cookies = tmp_path / "x_cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
        settings.x_cookie_file = str(cookies)
        seen = []
        site({"url": "https://cdn.example.com/a.m4a"}, download=lambda ydl: {}, seen=seen)
        engine = VodEngine()
        url = "https://x.com/i/spaces/1OwxWwQOPlNxQ"
        task = await _start(engine, url)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.COMPLETED
        assert [seen_url for seen_url, _ in seen] == [url, url]
        lent = seen[0][1]["cookiefile"]
        assert lent and lent != str(cookies)
        # 영상이 있는 Space에서 소리만 남기지 않는다.
        assert "postprocessors" not in {k for k, v in seen[1][1].items() if v}

    async def test_audio_only_page_is_saved_as_is(self, tmp_path):
        """화질 설정이 영상을 요구해도 소리만 있는 Space를 받을 수 있어야 한다."""
        engine = VodEngine()
        source = tmp_path / "space.m4a"
        source.write_bytes(b"audio")
        task = VodDownloadTask(url="https://x.com/i/spaces/1OwxWwQOPlNxQ", output_dir=str(tmp_path / "out"))
        audio = {
            "format_id": "audio", "url": source.as_uri(), "ext": "m4a",
            "vcodec": "none", "acodec": "aac",
        }
        for quality in ("best", "1080p", "480p"):
            task.quality = quality
            opts = {
                **engine._build_ytdlp_options(task), "enable_file_urls": True, "fixup": "never",
                "overwrites": True,
            }

            def fetch():
                with yt_dlp.YoutubeDL(opts) as ydl:
                    return ydl.process_ie_result(
                        {"id": "1", "title": "s", "formats": [dict(audio)], "extractor": "t",
                         "extractor_key": "T", "webpage_url": task.url},
                        download=True,
                    )

            saved = (await run_in_worker(fetch))["requested_downloads"][0]["filepath"]
            assert saved.endswith(".m4a")
            assert Path(saved).read_bytes() == b"audio"


@pytest.mark.asyncio
class TestClip:
    CLIP = "https://chzzk.naver.com/clips/abc123"

    @pytest.fixture
    def clip_api(self, monkeypatch):
        body = {"content": {
            "contentTitle": "같은/제목", "ownerChannel": {"channelName": "채널"},
            "videoId": "hash", "inKey": "SECRET-KEY",
        }}
        real_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
        monkeypatch.setattr(
            "app.engine.vod.httpx.AsyncClient", lambda **kw: real_client(transport=transport, **kw)
        )
        return body["content"]

    async def test_history_keeps_the_clip_address_and_final_name(self, clip_api, site, tmp_path):
        """곧 만료되는 재생 주소와 바뀌기 전의 파일 이름이 이력에 남았다."""
        folder = tmp_path / "vod"

        def download(ydl):
            path = folder / f"playback-{len(list(folder.iterdir()))}.mp4"
            path.write_bytes(b"clip")
            return {"requested_downloads": [{"filepath": str(path)}]}

        site({"url": "https://cdn.example.com/a.mp4", "title": "playback"}, download=download)
        notifier = Mock()
        engine = VodEngine(notifier=notifier)
        for _ in range(2):
            task = await _start(engine, self.CLIP)
            await asyncio.wait_for(task.download_task, timeout=5)
            assert task.state == State.COMPLETED

        records = VodRepository().list_all()
        assert [r["url"] for r in records] == [self.CLIP, self.CLIP]
        assert all(Path(r["output_path"]).read_bytes() == b"clip" for r in records)
        # 제목이 같은 다른 클립을 덮어쓰지 않는다.
        assert {Path(r["output_path"]).name for r in records} == {
            "[채널] 같은_제목.mp4", "[채널] 같은_제목 (2).mp4",
        }
        assert notifier.notify.call_args.kwargs["description"] == "제목: **[채널] 같은_제목**"

    async def test_long_names_fit_the_file_system(self, clip_api, site, monkeypatch):
        """재생 키가 들어간 이름은 200자를 넘어, 저장 폴더 경로가 길면 Windows에서 받지 못했다."""
        monkeypatch.setattr("app.core.utils._FILENAME_LIMIT_IN_BYTES", True)
        clip_api["contentTitle"] = "가" * 100
        received = []

        def download(ydl):
            path = Path(ydl.prepare_filename({
                "id": "hash?key=" + "k" * 120, "title": "hash", "ext": "mp4", "extractor_key": "Generic",
            }))
            received.append(path.name)
            path.write_bytes(b"clip")
            return {"requested_downloads": [{"filepath": str(path)}]}

        site({"url": "https://cdn.example.com/a.mp4"}, download=download)
        task = await _start(VodEngine(), self.CLIP)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.COMPLETED
        assert len(received[0]) < 60
        saved = Path(task.output_path)
        assert saved.read_bytes() == b"clip"
        assert saved.name.startswith("[채널] 가가")
        assert len(saved.name.encode()) <= 255


_FAKE_FFMPEG = """
import sys, time
mode, output = sys.argv[1:3]
with open(output, "wb", buffering=0) as out:
    if mode == "broken":
        sys.exit("Error opening input: Invalid data found when processing input")
    out.write(b"audio")
    while mode == "endless":
        time.sleep(0.02)
"""


@pytest.mark.asyncio
class TestSpacePlaylist:
    URL = "https://prod-fastly.video.pscp.tv/a/master_playlist.m3u8"

    @pytest.fixture
    def ffmpeg(self, tmp_path, monkeypatch):
        """ffmpeg 자리에 mode대로 움직이는 프로그램을 띄우고 받은 인자를 기록한다."""
        script = tmp_path / "fake_ffmpeg.py"
        script.write_text(_FAKE_FFMPEG, encoding="utf-8")
        state = Mock(mode="done", calls=[])
        real_exec = asyncio.create_subprocess_exec

        async def spawn(program, *args, **kwargs):
            if program != "ffmpeg":
                return await real_exec(program, *args, **kwargs)
            state.calls.append(args)
            return await real_exec(
                sys.executable, "-X", "utf8", str(script), state.mode, args[-1], **kwargs
            )

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

        def respond(request):
            state.on_request()
            nested = "#EXTM3U\nlist.m3u8\n" if "master" in request.url.path else "#EXTM3U\n0.aac\n"
            return httpx.Response(200, text=nested)

        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            "app.engine.vod.httpx.AsyncClient",
            lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw),
        )
        return state

    async def test_cancel_ends_ffmpeg_and_leaves_nothing_behind(self, ffmpeg, tmp_path):
        ffmpeg.mode = "endless"
        engine = VodEngine()
        task = await _start(engine, self.URL)
        folder = tmp_path / "vod"
        await _wait_until(lambda: any(f.suffix == ".m4a" and f.stat().st_size for f in folder.iterdir()))

        engine.cancel_download(task.task_id)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.CANCELLED
        assert list(folder.iterdir()) == []

    async def test_cancel_while_preparing_leaves_nothing_behind(self, ffmpeg, tmp_path):
        """재생목록을 조회하는 동안 취소하면 임시 .m3u8 파일이 저장 폴더에 남았다."""
        engine = VodEngine()
        ffmpeg.on_request = lambda: engine.cancel_download(next(iter(engine._tasks)))
        task = await _start(engine, self.URL)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.CANCELLED
        assert ffmpeg.calls == []
        assert list((tmp_path / "vod").iterdir()) == []

    async def test_attempts_share_one_file_and_report_the_reason(self, ffmpeg, tmp_path, monkeypatch):
        """시도할 때마다 새 이름을 지어 빈 파일이 쌓였다."""
        ffmpeg.mode = "broken"
        monkeypatch.setattr("app.engine.vod.asyncio.sleep", AsyncMock())
        notifier = Mock()
        engine = VodEngine(notifier=notifier)
        task = await _start(engine, self.URL)
        await asyncio.wait_for(task.download_task, timeout=10)

        assert task.state == State.ERROR
        assert "Invalid data found" in task.error_message
        assert len({args[-1] for args in ffmpeg.calls}) == 1
        assert len(ffmpeg.calls) == task.max_retries
        assert list((tmp_path / "vod").iterdir()) == []  # 받은 것이 없으면 빈 파일도 남기지 않는다.
        assert notifier.notify.call_args.kwargs["kind"] == NotificationKind.VOD_FAILED

    async def test_finished_recording_is_saved(self, ffmpeg, tmp_path):
        engine = VodEngine()
        task = await _start(engine, self.URL)
        await asyncio.wait_for(task.download_task, timeout=5)

        assert task.state == State.COMPLETED
        assert Path(task.output_path).read_bytes() == b"audio"
        # 응답이 멈춘 조각 하나 때문에 다운로드가 영원히 끝나지 않으면 안 된다.
        assert "-rw_timeout" in ffmpeg.calls[0]
        assert [f.name for f in (tmp_path / "vod").iterdir()] == [Path(task.output_path).name]
