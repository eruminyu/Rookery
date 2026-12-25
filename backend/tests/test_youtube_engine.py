import pytest
from app.engine.youtube import YoutubeLiveEngine
from app.core.utils import extract_youtube_id
from app.engine.base import Platform


@pytest.mark.asyncio
async def test_youtube_id_extraction():
    # 1. URL 기반 파싱 테스트
    assert extract_youtube_id("https://www.youtube.com/@GoogleDeepMind") == "@GoogleDeepMind"
    assert extract_youtube_id("https://www.youtube.com/@GoogleDeepMind/live") == "@GoogleDeepMind"
    assert extract_youtube_id("https://youtube.com/@GoogleDeepMind") == "@GoogleDeepMind"
    
    # 2. 채널 ID 파싱 테스트
    channel_url = "https://www.youtube.com/channel/UC-9-kyTE8y5JhEl5xWd-R4A"
    assert extract_youtube_id(channel_url) == "UC-9-kyTE8y5JhEl5xWd-R4A"
    assert extract_youtube_id(channel_url + "/live") == "UC-9-kyTE8y5JhEl5xWd-R4A"

    # 3. 단일 식별자 파싱 및 자동 보정 테스트
    assert extract_youtube_id("@GoogleDeepMind") == "@GoogleDeepMind"
    assert extract_youtube_id("UC-9-kyTE8y5JhEl5xWd-R4A") == "UC-9-kyTE8y5JhEl5xWd-R4A"
    # 골뱅이가 누락된 핸들명의 자동 보정 테스트
    assert extract_youtube_id("GoogleDeepMind") == "@GoogleDeepMind"


async def _check_for_real(channel_id: str) -> dict:
    """실제 유튜브에 묻는다. 접속이 막힌 환경(CI의 IP 차단 등)에서는 건너뛴다."""
    try:
        return await YoutubeLiveEngine().check_live_status(channel_id)
    except RuntimeError as e:
        pytest.skip(str(e))


@pytest.mark.asyncio
async def test_youtube_live_engine_offline():
    # 실제 존재하는 채널(예: @GoogleDeepMind)은 보통 오프라인 상태일 것입니다.
    # 이를 통해 엔진이 정상적으로 HTTP 요청을 보내고 오프라인 상태(is_live=False)를 파싱하는지 실측합니다.
    engine = YoutubeLiveEngine()
    status = await _check_for_real("@GoogleDeepMind")
    
    # 기본 메타데이터 검증
    assert status["channel_id"] == "@GoogleDeepMind"
    # 실시간 생방송 중이 아닐 경우 is_live는 False여야 함
    assert isinstance(status["is_live"], bool)
    
    # get_stream_url 정상 반환 검증
    stream_url = engine.get_stream_url("@GoogleDeepMind")
    assert stream_url == "https://www.youtube.com/@GoogleDeepMind/live"


@pytest.mark.asyncio
async def test_youtube_live_engine_invalid_channel():
    # 존재하지 않는 임의의 채널에 대한 예외 처리 검증
    status = await _check_for_real("@this_channel_does_not_exist_123456789")
    
    assert status["is_live"] is False
    assert status["viewer_count"] == 0


def test_to_composite_key_preserves_all_platforms_including_youtube():
    from app.api.stream import _to_composite_key

    for platform in Platform:
        key = f"{platform.value}:@sample"
        assert _to_composite_key(key) == key

    assert _to_composite_key("youtube:@ArisugawaRinne") == "youtube:@ArisugawaRinne"
    assert _to_composite_key("abc123") == "chzzk:abc123"
    assert _to_composite_key("https://chzzk.naver.com/live/abc123") == "chzzk:abc123"


def test_extract_youtube_id_rejects_non_channel_urls_and_display_names():
    invalid_inputs = [
        "",
        "   ",
        "https://www.youtube.com/live/Kw9Q5SvDNNo?si=XvTa3OwK2Q_q1Ovy",
        "https://www.youtube.com/watch?v=Kw9Q5SvDNNo",
        "https://youtu.be/Kw9Q5SvDNNo",
        "Arisugawa Rinne Ch. 有栖川 璘音 아리스가와 린네",
        "@Arisugawa Rinne",
        "https://www.youtube.com/@",
        "https://www.youtube.com/channel/",
    ]
    for bad in invalid_inputs:
        with pytest.raises(ValueError):
            extract_youtube_id(bad)


@pytest.mark.asyncio
async def test_resolve_youtube_channel_id_from_live_url_owner_profile(monkeypatch):
    from types import SimpleNamespace
    from app.engine.youtube import resolve_youtube_channel_id

    class FakeClient:
        async def get(self, url, headers=None, follow_redirects=True):
            return SimpleNamespace(
                status_code=200,
                text='"ownerProfileUrl":"http://www.youtube.com/@ArisugawaRinne","channelId":"UCk_fQ6ONt8QGaEfvGlvWvdg"',
            )

    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: FakeClient())

    resolved = await resolve_youtube_channel_id(
        "https://www.youtube.com/live/Kw9Q5SvDNNo?si=XvTa3OwK2Q_q1Ovy"
    )
    assert resolved == "@ArisugawaRinne"


@pytest.mark.asyncio
async def test_resolve_youtube_channel_id_falls_back_to_channel_id(monkeypatch):
    from types import SimpleNamespace
    from app.engine.youtube import resolve_youtube_channel_id

    class FakeClient:
        async def get(self, url, headers=None, follow_redirects=True):
            return SimpleNamespace(
                status_code=200,
                text='"channelId":"UCk_fQ6ONt8QGaEfvGlvWvdg"',
            )

    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: FakeClient())

    resolved = await resolve_youtube_channel_id("https://youtu.be/Kw9Q5SvDNNo")
    assert resolved == "UCk_fQ6ONt8QGaEfvGlvWvdg"


@pytest.mark.asyncio
async def test_resolve_youtube_channel_id_raises_on_failure(monkeypatch):
    from types import SimpleNamespace
    from app.engine.youtube import resolve_youtube_channel_id

    class FakeClient:
        async def get(self, url, headers=None, follow_redirects=True):
            return SimpleNamespace(status_code=404, text="Not Found")

    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: FakeClient())

    with pytest.raises(ValueError):
        await resolve_youtube_channel_id("https://www.youtube.com/live/Kw9Q5SvDNNo")


class _RedirectingClient:
    """요청받은 주소를 기록하고 미리 정한 응답을 차례로 돌려준다."""

    def __init__(self, responses):
        self.requested = []
        self._responses = list(responses)

    async def get(self, url, headers=None, follow_redirects=True):
        assert follow_redirects is False
        self.requested.append(url)
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_resolve_youtube_channel_id_never_requests_other_hosts(monkeypatch):
    from app.engine.youtube import resolve_youtube_channel_id

    client = _RedirectingClient([])
    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: client)

    for url in (
        "http://127.0.0.1:8000/api/settings?u=youtube.com/",
        "https://youtube.com.example.net/live/Kw9Q5SvDNNo",
    ):
        with pytest.raises(ValueError):
            await resolve_youtube_channel_id(url)
    assert client.requested == []


@pytest.mark.asyncio
async def test_resolve_youtube_channel_id_follows_redirects_only_inside_youtube(monkeypatch):
    from types import SimpleNamespace
    from app.engine.youtube import resolve_youtube_channel_id

    inside = _RedirectingClient([
        SimpleNamespace(status_code=303, headers={"location": "/watch?v=Kw9Q5SvDNNo"}),
        SimpleNamespace(status_code=200, text='"channelId":"UCk_fQ6ONt8QGaEfvGlvWvdg"'),
    ])
    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: inside)
    resolved = await resolve_youtube_channel_id("https://www.youtube.com/live/Kw9Q5SvDNNo")
    assert resolved == "UCk_fQ6ONt8QGaEfvGlvWvdg"
    assert inside.requested[1] == "https://www.youtube.com/watch?v=Kw9Q5SvDNNo"

    outside = _RedirectingClient([
        SimpleNamespace(status_code=302, headers={"location": "http://192.168.0.1/admin"}),
    ])
    monkeypatch.setattr("app.engine.youtube.get_http_client", lambda: outside)
    with pytest.raises(ValueError):
        await resolve_youtube_channel_id("https://www.youtube.com/live/Kw9Q5SvDNNo")
    assert outside.requested == ["https://www.youtube.com/live/Kw9Q5SvDNNo"]


@pytest.mark.asyncio
async def test_check_via_ytdlp_passes_node_js_runtime(monkeypatch):
    import json

    monkeypatch.setattr(
        "app.core.config.Settings.resolve_ytdlp_path", lambda self, auto_download=False: "yt-dlp"
    )
    cmds = []

    class FakeProc:
        returncode = 0

        async def communicate(self):
            return json.dumps({"is_live": True, "title": "테스트"}).encode(), b""

    async def fake_exec(*cmd, **kwargs):
        cmds.append(list(cmd))
        return FakeProc()

    monkeypatch.setattr("app.engine.youtube.asyncio.create_subprocess_exec", fake_exec)

    engine = YoutubeLiveEngine()
    is_live, info = await engine._check_via_ytdlp("https://www.youtube.com/@ArisugawaRinne/live")

    assert is_live is True
    assert info["title"] == "테스트"
    assert cmds[0][cmds[0].index("--js-runtimes") + 1] == "node"
