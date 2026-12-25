"""방송 상태 조회 테스트.

조회 실패를 오프라인으로 답하면 감시 루프가 방송이 끝난 줄 알고 녹화를 끊는다.
어떤 응답이 '오프라인'이고 어떤 응답이 '모름'인지 플랫폼마다 고정한다.
"""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import get_settings
from app.engine.twitcasting import TwitcastingEngine, borrow_cookie_file
from app.engine.x_spaces import XSpacesEngine, is_space_page_url
from app.engine.youtube import YoutubeLiveEngine

pytestmark = pytest.mark.asyncio


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _fail(request):
    raise httpx.ConnectError("연결 끊김", request=request)


class TestTwitcasting:
    def _serve(self, monkeypatch, handler) -> TwitcastingEngine:
        client = _client(handler)
        monkeypatch.setattr("app.engine.twitcasting.get_http_client", lambda: client)
        return TwitcastingEngine()

    async def test_404_means_offline(self, monkeypatch):
        engine = self._serve(monkeypatch, lambda request: httpx.Response(404))
        assert (await engine.check_live_status("someone"))["is_live"] is False

    async def test_live(self, monkeypatch):
        body = {"movie": {"is_live": True, "title": "방송"}, "broadcaster": {"screen_id": "someone"}}
        engine = self._serve(monkeypatch, lambda request: httpx.Response(200, json=body))
        status = await engine.check_live_status("someone")
        assert (status["is_live"], status["title"]) == (True, "방송")

    @pytest.mark.parametrize("code", [429, 500, 503])
    async def test_server_trouble_is_not_offline(self, monkeypatch, code):
        engine = self._serve(monkeypatch, lambda request: httpx.Response(code))
        with pytest.raises(httpx.HTTPStatusError):
            await engine.check_live_status("someone")

    async def test_lost_connection_is_not_offline(self, monkeypatch):
        with pytest.raises(httpx.ConnectError):
            await self._serve(monkeypatch, _fail).check_live_status("someone")

    async def test_rejected_key_says_what_to_check(self, monkeypatch):
        engine = self._serve(monkeypatch, lambda request: httpx.Response(401))
        with pytest.raises(PermissionError, match="Client ID"):
            await engine.check_live_status("someone")


class TestYoutube:
    NOT_LIVE = (1, "", "ERROR: [youtube:tab] @someone: The channel is not currently live")
    BLOCKED = (1, "", "ERROR: [youtube] Sign in to confirm you're not a bot")

    def _serve(self, monkeypatch, handler, ytdlp) -> YoutubeLiveEngine:
        client = _client(handler)
        monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: client)
        monkeypatch.setattr("app.engine.youtube.run_captured", AsyncMock(return_value=ytdlp))
        monkeypatch.setattr(type(get_settings()), "resolve_ytdlp_path", lambda self: "yt-dlp")
        return YoutubeLiveEngine()

    async def test_ordinary_page_means_offline(self, monkeypatch):
        page = httpx.Response(200, text="<html>채널 홈</html>")
        engine = self._serve(monkeypatch, lambda request: page, self.NOT_LIVE)
        assert (await engine.check_live_status("@someone"))["is_live"] is False

    async def test_unknown_channel_means_offline(self, monkeypatch):
        engine = self._serve(monkeypatch, lambda request: httpx.Response(404), self.BLOCKED)
        assert (await engine.check_live_status("@someone"))["is_live"] is False

    @pytest.mark.parametrize("handler", [lambda request: httpx.Response(429), _fail])
    async def test_nothing_could_be_checked(self, monkeypatch, handler):
        engine = self._serve(monkeypatch, handler, self.BLOCKED)
        with pytest.raises(RuntimeError, match="확인하지 못했습니다"):
            await engine.check_live_status("@someone")

    async def test_ytdlp_answer_is_enough_when_the_page_is_blocked(self, monkeypatch):
        blocked = lambda request: httpx.Response(429)  # noqa: E731
        engine = self._serve(monkeypatch, blocked, self.NOT_LIVE)
        assert (await engine.check_live_status("@someone"))["is_live"] is False

        info = json.dumps({"is_live": True, "title": "방송", "uploader": "채널"})
        engine = self._serve(monkeypatch, blocked, (0, info, ""))
        assert (await engine.check_live_status("@someone"))["title"] == "방송"

    async def test_escaped_names_are_readable(self, monkeypatch):
        page = (
            "<title>Tom &amp; Jerry&#39;s &quot;Live&quot; - YouTube</title>"
            '<link rel="image_src" href="https://i.ytimg.com/a.jpg?x=1&amp;y=2">'
            '{"isLive":true,"author":"R\\u0026B \\"One\\" \\ud55c\\uae00"}'
        )
        engine = self._serve(
            monkeypatch, lambda request: httpx.Response(200, text=page), self.BLOCKED
        )
        status = await engine.check_live_status("@someone")
        assert status["title"] == "Tom & Jerry's \"Live\""
        assert status["channel_name"] == 'R&B "One" 한글'
        assert status["thumbnail_url"] == "https://i.ytimg.com/a.jpg?x=1&y=2"


class TestXSpaces:
    USER = {"data": {"user": {"result": {"rest_id": "42"}}}}

    @pytest.fixture
    def cookies(self, tmp_path):
        path = tmp_path / "x.txt"
        path.write_text(
            "".join(f".x.com\tTRUE\t/\tTRUE\t0\t{name}\tvalue\n" for name in ("auth_token", "ct0")),
            encoding="utf-8",
        )
        get_settings().x_cookie_file = str(path)
        return path

    @staticmethod
    def _timeline(*urls) -> dict:
        entries = [
            {"content": {"itemContent": {"tweet_results": {"result": {
                "legacy": {"entities": {"urls": [{"expanded_url": url}]}}
            }}}}}
            for url in urls
        ]
        timeline = {"timeline": {"instructions": [{"entries": entries}]}}
        return {"data": {"user": {"result": {"timeline_v2": timeline}}}}

    def _serve(self, monkeypatch, **answers) -> XSpacesEngine:
        """요청 주소에 들어 있는 이름(UserTweets 등)으로 답을 고른다."""

        def handler(request):
            for name, answer in answers.items():
                if name in request.url.path:
                    return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
            raise AssertionError(f"예상하지 못한 요청: {request.url.path}")

        real = httpx.AsyncClient
        monkeypatch.setattr(
            "app.engine.x_spaces.engine.httpx.AsyncClient",
            lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
        )
        return XSpacesEngine()

    async def test_no_space_means_offline(self, monkeypatch, cookies):
        engine = self._serve(monkeypatch, UserByScreenName=self.USER, UserTweets=self._timeline())
        assert (await engine.check_live_status("someone"))["is_live"] is False

    @pytest.mark.parametrize(("state", "expected"), [("Running", True), ("Ended", False), ("", False)])
    async def test_space_state_decides(self, monkeypatch, cookies, state, expected):
        engine = self._serve(
            monkeypatch,
            UserByScreenName=self.USER,
            UserTweets=self._timeline("https://x.com/i/spaces/1abc"),
            AudioSpaceById={"data": {"audioSpace": {"metadata": {"state": state, "title": "수다"}}}},
        )
        status = await engine.check_live_status("someone")
        assert status["is_live"] is expected
        assert status["space_id"] == ("1abc" if expected else None)

    @pytest.mark.parametrize("step", ["UserByScreenName", "UserTweets", "AudioSpaceById"])
    async def test_failure_at_any_step_is_not_offline(self, monkeypatch, cookies, step):
        answers = {
            "UserByScreenName": self.USER,
            "UserTweets": self._timeline("https://x.com/i/spaces/1abc"),
            "AudioSpaceById": {},
        }
        engine = self._serve(monkeypatch, **{**answers, step: httpx.Response(429)})
        with pytest.raises(httpx.HTTPStatusError):
            await engine.check_live_status("someone")

    async def test_outdated_queries_are_not_offline(self, monkeypatch, cookies):
        engine = self._serve(monkeypatch, UserByScreenName=self.USER, UserTweets=httpx.Response(400))
        with pytest.raises(RuntimeError, match="타임라인"):
            await engine.check_live_status("someone")

    async def test_expired_cookie_says_what_to_do(self, monkeypatch, cookies):
        engine = self._serve(monkeypatch, UserByScreenName=httpx.Response(401))
        with pytest.raises(PermissionError, match="쿠키가 만료"):
            await engine.check_live_status("someone")

    async def test_missing_cookie_is_not_offline(self):
        get_settings().x_cookie_file = None
        with pytest.raises(ValueError, match="쿠키 파일이 설정되지"):
            await XSpacesEngine().check_live_status("someone")

    async def test_page_links_get_a_copy_of_the_x_cookies(self, cookies):
        with borrow_cookie_file("https://x.com/i/spaces/1abc") as lent:
            assert lent != str(cookies)
            with open(lent, encoding="utf-8") as copy:
                assert copy.read() == cookies.read_text(encoding="utf-8")
        with borrow_cookie_file("https://prod-fastly.video.pscp.tv/a/master_playlist.m3u8") as lent:
            assert lent is None

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("https://x.com/i/spaces/1BdGYyg", True),
            ("https://twitter.com/i/spaces/1BdGYyg?s=20", True),
            ("https://mobile.twitter.com/i/spaces/1BdGYyg/peek", True),
            ("https://x.com/someone/status/1", False),
            ("https://notx.com/i/spaces/1BdGYyg", False),
            ("https://example.com/?u=https://x.com/i/spaces/1BdGYyg", False),
        ],
    )
    async def test_page_link_is_recognised_by_its_host(self, url, expected):
        assert is_space_page_url(url) is expected
