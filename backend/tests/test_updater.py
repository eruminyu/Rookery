"""업데이트 확인 테스트.

확인에 실패했는데 알리지 않으면 화면에는 '최신 버전'으로 보여, 새 버전이 나와도 모르고 지나간다.
"""

import sys
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest

import app.engine.updater as updater_module
from app.api.system import _detect_environment
from app.engine.updater import UpdaterService
from app.version import __version__

pytestmark = pytest.mark.asyncio

_RELEASE = {"tag_name": "v99.0.0", "body": "변경 사항", "html_url": "https://example.com/release"}


@pytest.fixture
def github(monkeypatch):
    """GitHub의 응답을 정하는 함수를 돌려준다."""
    client = httpx.AsyncClient

    def answer(handler) -> None:
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            "app.engine.updater.httpx.AsyncClient", lambda **_: client(transport=transport)
        )

    return answer


def _offline(request):
    raise httpx.ConnectError("getaddrinfo failed", request=request)


async def test_new_version_is_reported_without_error(github):
    github(lambda _: httpx.Response(200, json=_RELEASE))
    info = await UpdaterService().check_update_now()
    assert (info["latest_version"], info["has_update"]) == ("99.0.0", True)
    assert info["check_error"] is None


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (_offline, "연결하지 못했습니다"),
        (lambda _: httpx.Response(403), "요청 한도"),
        (lambda _: httpx.Response(502), "HTTP 502"),
        (lambda _: httpx.Response(200, text="<html>점검 중</html>"), ""),
    ],
    ids=["offline", "rate-limit", "server-error", "not-json"],
)
async def test_failed_check_is_not_shown_as_up_to_date(github, handler, reason):
    github(handler)
    updater = UpdaterService()
    info = await updater.check_update_now()
    assert info["check_error"] and reason in info["check_error"]
    assert info["current_version"] == __version__
    # 화면을 새로 열어도 실패한 상태로 보여야 한다.
    assert updater.get_cached_info()["check_error"] == info["check_error"]


async def test_failure_keeps_the_known_release_until_the_next_success(github):
    updater = UpdaterService()
    github(lambda _: httpx.Response(200, json=_RELEASE))
    await updater.check_update_now()

    github(_offline)
    info = await updater.check_update_now()
    assert info["check_error"] and info["has_update"]

    github(lambda _: httpx.Response(200, json=_RELEASE))
    assert (await updater.check_update_now())["check_error"] is None


async def test_repository_without_releases_is_not_an_error(github):
    github(lambda _: httpx.Response(404))
    assert (await UpdaterService().check_update_now())["check_error"] is None


@pytest.mark.parametrize(
    ("mark", "environment"),
    [("frozen", "windows-exe"), ("rookery_zip", "windows-zip"), ("neither", "linux-native")],
)
async def test_update_guide_fits_the_installed_form(monkeypatch, mark, environment):
    monkeypatch.setattr(sys, mark, True, raising=False)
    assert _detect_environment() == environment


class TestBundledYtdlp:
    """배포본의 bin/에 있는 yt-dlp만, 오래됐을 때만 올린다."""

    @pytest.fixture(params=["frozen", "rookery_zip"], ids=["exe", "zip"])
    def bundle(self, request, monkeypatch, tmp_path):
        """배포본으로 실행한 것처럼 꾸미고, 실행한 yt-dlp 명령을 기록한다."""
        ytdlp = tmp_path / "bin" / ("yt-dlp.exe" if request.param == "frozen" else "yt-dlp")
        ytdlp.parent.mkdir()
        ytdlp.touch()
        monkeypatch.setattr(sys, request.param, True, raising=False)
        monkeypatch.setattr(sys, "executable", str(tmp_path / "Rookery.exe"))
        monkeypatch.setattr("app.core.config.shutil.which", lambda _: None)

        bundle = SimpleNamespace(
            mark=request.param, file=ytdlp,
            age=100, version=None, update_result=(0, "Updated yt-dlp", ""), commands=[],
        )

        async def run(*command, timeout):
            assert str(ytdlp) in command
            bundle.commands.append(command[-1])
            if command[-1] == "--update":
                if isinstance(bundle.update_result, Exception):
                    raise bundle.update_result
                return bundle.update_result
            if bundle.version is not None:
                return 0, bundle.version, ""
            return 0, f"{date.today() - timedelta(days=bundle.age):%Y.%m.%d}\n", ""

        monkeypatch.setattr(updater_module, "run_captured", run)
        return bundle

    async def test_old_copy_is_updated(self, bundle):
        await UpdaterService().refresh_ytdlp()
        assert bundle.commands == ["--version", "--update", "--version"]

    @pytest.mark.parametrize("version", [None, "이상한 출력", ""])
    async def test_recent_or_unknown_copy_is_left_alone(self, bundle, version):
        bundle.age, bundle.version = 10, version
        await UpdaterService().refresh_ytdlp()
        assert bundle.commands == ["--version"]

    @pytest.mark.parametrize(
        "result", [(100, "", "ERROR: Unable to obtain version info"), TimeoutError(), OSError("차단됨")]
    )
    async def test_failed_update_does_not_stop_the_app(self, bundle, result):
        bundle.update_result = result
        await UpdaterService().refresh_ytdlp()
        assert bundle.commands == ["--version", "--update"]

    async def test_copy_outside_bin_is_left_alone(self, bundle, monkeypatch, tmp_path):
        """exe는 사용자가 따로 설치한 것을, zip은 함께 든 패키지를 쓰고 있는 상황이다."""
        monkeypatch.setattr("app.core.config.shutil.which", lambda _: str(tmp_path / "yt-dlp.exe"))
        bundle.file.unlink()
        await UpdaterService().refresh_ytdlp()
        assert bundle.commands == []

    async def test_only_the_packaged_app_updates_it(self, bundle, monkeypatch):
        monkeypatch.setattr(sys, bundle.mark, False)
        await UpdaterService().refresh_ytdlp()
        assert bundle.commands == []
