"""화면·알림·로그로 나가는 오류 문구 테스트."""

import logging
import sys

import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import describe_error, describe_output, mask_secrets
from app.core.logger import _attach_uvicorn_logging, _make_formatter, setup_logger


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://api.example.com/live?token=abc")
    return httpx.HTTPStatusError(
        "Client error", request=request, response=httpx.Response(status, request=request)
    )


class TestMaskSecrets:
    def test_saved_values_are_hidden(self):
        settings = get_settings()
        settings.nid_ses = "AAAA-very-long-session-value"
        settings.discord_bot_token = "bot-token-value-123"
        text = mask_secrets("헤더: AAAA-very-long-session-value / bot-token-value-123")
        assert "very-long" not in text
        assert "bot-token" not in text

    def test_cookies_not_in_settings_are_recognised_by_name(self):
        """파일로 올린 쿠키는 설정값과 비교할 수 없다."""
        text = mask_secrets("Cookie: auth_token=1a2b3c4d; ct0=zzz999; lang=ko")
        assert text == "Cookie: auth_token=***; ct0=***; lang=ko"

    def test_short_values_do_not_erase_ordinary_text(self):
        get_settings().nid_aut = "a"
        assert mask_secrets("a channel is live") == "a channel is live"


class TestLogs:
    def test_traceback_does_not_leak_cookies(self):
        """httpx는 헤더에 쓸 수 없는 문자가 있으면 헤더 값 전체를 예외 문구에 담는다."""
        get_settings().nid_aut = "saved-aut-value"
        try:
            raise httpx.LocalProtocolError(
                "Illegal header value b'NID_AUT=saved-aut-value; NID_SES=other-ses-value\\n'"
            )
        except httpx.LocalProtocolError:
            record = logging.LogRecord(
                "chzzk", logging.ERROR, __file__, 1, "조회 실패: %s", ("saved-aut-value",), sys.exc_info()
            )

        text = _make_formatter().format(record)

        assert "Traceback" in text and "조회 실패" in text
        assert "saved-aut-value" not in text
        assert "other-ses-value" not in text

    def test_every_handler_hides_secrets(self, tmp_path, monkeypatch):
        """앱과 같은 방법으로 만든 로거는 콘솔, 파일, uvicorn 어디에서도 비밀값을 가린다."""
        uvicorn_loggers = [logging.getLogger(name) for name in ("uvicorn", "uvicorn.access")]
        for uvicorn_logger in uvicorn_loggers:
            monkeypatch.setattr(uvicorn_logger, "handlers", [])
        monkeypatch.setattr(logging, "raiseExceptions", logging.raiseExceptions)

        target = setup_logger("chzzk-handler-test", log_dir=str(tmp_path))
        _attach_uvicorn_logging(target)
        try:
            handlers = [h for source in (target, *uvicorn_loggers) for h in source.handlers]
            assert len(handlers) == 5, "콘솔과 파일, 그 둘을 함께 쓰는 uvicorn, 접근 로그"
            assert all(type(h.formatter) is type(_make_formatter()) for h in handlers)
        finally:
            for handler in target.handlers:
                handler.close()
            target.handlers.clear()


    def test_unusable_folder_does_not_stop_the_app(self, tmp_path):
        blocked = tmp_path / "logs"
        blocked.touch()  # 같은 이름의 파일이 있어 폴더를 만들 수 없다.

        target = setup_logger("chzzk-blocked-test", log_dir=str(blocked))
        try:
            assert len(target.handlers) == 1, "콘솔에는 계속 기록해야 한다."
        finally:
            target.handlers.clear()


class TestDescribeError:
    def test_http_status(self):
        assert describe_error(_http_error(503)) == "서버가 HTTP 503 오류로 응답했습니다."

    @pytest.mark.parametrize(
        ("error", "expected"),
        [
            (httpx.ReadTimeout("timed out"), "제한 시간"),
            (httpx.ConnectError("[Errno 11001] getaddrinfo failed"), "연결하지 못했습니다"),
            (httpx.LocalProtocolError("Illegal header value b'NID_AUT=secret\\n'"), "쿠키"),
        ],
    )
    def test_network_errors_are_explained(self, error, expected):
        text = describe_error(error)
        assert expected in text
        assert "secret" not in text

    def test_stream_tokens_in_urls_are_dropped(self):
        text = describe_error(RuntimeError("열기 실패: https://cdn.example.com/a.m3u8?hdnts=exp~hmac=1"))
        assert text == "열기 실패: https://cdn.example.com/a.m3u8"

    def test_long_multiline_text_becomes_one_short_line(self):
        text = describe_error(RuntimeError("첫 줄\n" + "가" * 1000))
        assert "\n" not in text
        assert len(text) <= 301

    def test_error_without_message_shows_its_type(self):
        assert describe_error(ValueError()) == "ValueError"


class TestDescribeOutput:
    def test_ffmpeg_conclusion_is_chosen(self):
        output = (
            "[https @ 0x1] HTTP error 403 Forbidden\n"
            "Error opening input files: Server returned 403 Forbidden (access denied)\n"
            "Conversion failed!\n"
        )
        assert describe_output(output) == (
            "Error opening input files: Server returned 403 Forbidden (access denied)"
        )

    def test_only_marked_lines_are_used(self):
        output = "ERROR: [twitter:spaces] Could not authenticate you\nWARNING: 마지막 경고"
        assert describe_output(output, marker="ERROR:") == (
            "[twitter:spaces] Could not authenticate you"
        )

    def test_nothing_to_show(self):
        assert describe_output("\n  \n") is None
        assert describe_output("WARNING: x", marker="ERROR:") is None
