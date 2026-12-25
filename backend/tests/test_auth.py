"""
test_auth.py
쿠키 파싱, 헤더 생성, yt-dlp 쿠키 빌드 테스트
"""

import errno
import os
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from app.engine.auth import AuthManager, ChzzkCookies
from app.core.config import Settings, get_settings


class TestChzzkCookies:
    """ChzzkCookies 데이터 클래스 테스트"""

    def test_to_cookie_string(self):
        """Cookie 헤더 문자열 생성 테스트"""
        cookies = ChzzkCookies(nid_aut="test_aut", nid_ses="test_ses")
        cookie_string = cookies.to_cookie_string()

        assert cookie_string == "NID_AUT=test_aut; NID_SES=test_ses"

    def test_to_dict(self):
        """딕셔너리 변환 테스트"""
        cookies = ChzzkCookies(nid_aut="test_aut", nid_ses="test_ses")
        cookie_dict = cookies.to_dict()

        assert cookie_dict == {
            "NID_AUT": "test_aut",
            "NID_SES": "test_ses",
        }

    def test_immutability(self):
        """frozen=True로 인한 불변성 테스트"""
        cookies = ChzzkCookies(nid_aut="test_aut", nid_ses="test_ses")

        with pytest.raises(AttributeError):
            cookies.nid_aut = "modified"  # type: ignore[misc]

    def test_to_netscape_string_and_reusable_cookie_stream(self):
        """yt-dlp cookiefile용 Netscape 포맷 및 다중 컨텍스트 재사용 검증"""
        import yt_dlp

        cookies = ChzzkCookies(nid_aut="test_aut", nid_ses="test_ses")
        netscape = cookies.to_netscape_string()
        assert netscape.startswith("# Netscape HTTP Cookie File\n")
        assert ".naver.com\tTRUE\t/\tTRUE\t0\tNID_AUT\ttest_aut" in netscape
        assert ".naver.com\tTRUE\t/\tTRUE\t0\tNID_SES\ttest_ses" in netscape

        stream = cookies.to_cookie_stream()
        opts = {"quiet": True, "no_warnings": True, "cookiefile": stream}
        # 메타데이터 조회와 파일명 준비 등 여러 YoutubeDL 컨텍스트에서 재사용해도 쿠키가 유지되어야 한다.
        for _ in range(2):
            with yt_dlp.YoutubeDL(opts) as ydl:
                header = ydl.cookiejar.get_cookie_header("https://api.chzzk.naver.com/service/v3/videos/1")
                assert "NID_AUT=test_aut" in header
                assert "NID_SES=test_ses" in header


def test_classify_stderr_deprecated_feature_as_warning():
    """yt-dlp의 Deprecated Feature 메시지는 ERROR가 아닌 WARNING으로 분류되어야 한다."""
    import logging
    from app.core.logger import _classify_stderr_line

    level, body = _classify_stderr_line(
        "Deprecated Feature: Passing cookies as a header is a potential security risk"
    )
    assert level == logging.WARNING
    assert "Passing cookies as a header" in body


class TestAuthManager:
    """AuthManager 클래스 테스트"""

    def test_is_authenticated_true(self):
        """인증 쿠키가 설정된 경우"""
        auth = AuthManager(nid_aut="test_aut", nid_ses="test_ses")

        assert auth.is_authenticated is True

    def test_is_authenticated_false_no_cookies(self):
        """쿠키가 설정되지 않은 경우"""
        # get_settings()를 mock하여 쿠키 없는 Settings 반환
        mock_settings = Settings(nid_aut=None, nid_ses=None)

        with patch('app.engine.auth.get_settings', return_value=mock_settings):
            auth = AuthManager(nid_aut=None, nid_ses=None)
            assert auth.is_authenticated is False

    def test_is_authenticated_false_partial_cookies(self):
        """쿠키가 부분적으로만 설정된 경우"""
        mock_settings = Settings(nid_aut=None, nid_ses=None)

        with patch('app.engine.auth.get_settings', return_value=mock_settings):
            auth1 = AuthManager(nid_aut="test_aut", nid_ses=None)
            auth2 = AuthManager(nid_aut=None, nid_ses="test_ses")

            assert auth1.is_authenticated is False
            assert auth2.is_authenticated is False

    def test_get_cookies_authenticated(self):
        """인증된 경우 쿠키 객체 반환"""
        auth = AuthManager(nid_aut="test_aut", nid_ses="test_ses")
        cookies = auth.get_cookies()

        assert cookies is not None
        assert cookies.nid_aut == "test_aut"
        assert cookies.nid_ses == "test_ses"

    def test_get_cookies_unauthenticated(self):
        """비인증 상태에서는 None 반환"""
        mock_settings = Settings(nid_aut=None, nid_ses=None)

        with patch('app.engine.auth.get_settings', return_value=mock_settings):
            auth = AuthManager(nid_aut=None, nid_ses=None)
            cookies = auth.get_cookies()

            assert cookies is None

    def test_get_http_headers_with_cookies(self):
        """인증 쿠키가 있는 경우 HTTP 헤더"""
        auth = AuthManager(nid_aut="test_aut", nid_ses="test_ses")
        headers = auth.get_http_headers()

        assert "User-Agent" in headers
        assert "Cookie" in headers
        assert headers["Cookie"] == "NID_AUT=test_aut; NID_SES=test_ses"

    def test_get_http_headers_without_cookies(self):
        """인증 쿠키가 없는 경우 HTTP 헤더"""
        mock_settings = Settings(nid_aut=None, nid_ses=None)

        with patch('app.engine.auth.get_settings', return_value=mock_settings):
            auth = AuthManager(nid_aut=None, nid_ses=None)
            headers = auth.get_http_headers()

            assert "User-Agent" in headers
            assert "Cookie" not in headers

    def test_get_ytdlp_cookies_with_auth(self):
        """인증 쿠키가 있는 경우 yt-dlp 쿠키 문자열"""
        auth = AuthManager(nid_aut="test_aut", nid_ses="test_ses")
        ytdlp_cookies = auth.get_ytdlp_cookies()

        assert ytdlp_cookies == "NID_AUT=test_aut; NID_SES=test_ses"

    def test_get_ytdlp_cookies_without_auth(self):
        """인증 쿠키가 없는 경우 None 반환"""
        mock_settings = Settings(nid_aut=None, nid_ses=None)

        with patch('app.engine.auth.get_settings', return_value=mock_settings):
            auth = AuthManager(nid_aut=None, nid_ses=None)
            ytdlp_cookies = auth.get_ytdlp_cookies()

            assert ytdlp_cookies is None

    def test_update_cookies(self):
        """쿠키 업데이트 및 .env 파일 저장 테스트"""
        auth = AuthManager(nid_aut="old_aut", nid_ses="old_ses")

        with patch("app.core.utils.update_env_file") as mock_update:
            auth.update_cookies(nid_aut="new_aut", nid_ses="new_ses")

            # 런타임 값 업데이트 확인
            assert auth._nid_aut == "new_aut"
            assert auth._nid_ses == "new_ses"
            assert auth.is_authenticated is True

            # .env 저장 함수 호출 확인
            mock_update.assert_called_once_with({"NID_AUT": "new_aut", "NID_SES": "new_ses"})

    def test_update_cookies_no_env_file(self):
        """
        런타임 쿠키 업데이트는 파일 저장 성공 여부와 관계없이 동작해야 함
        """
        auth = AuthManager(nid_aut="old_aut", nid_ses="old_ses")

        with patch("app.core.utils.update_env_file") as mock_update:
            auth.update_cookies(nid_aut="new_aut", nid_ses="new_ses")

            # 런타임 값은 업데이트됨
            assert auth._nid_aut == "new_aut"
            assert auth._nid_ses == "new_ses"
            assert auth.is_authenticated is True
            mock_update.assert_called_once()


#: 헤더로 쓸 수 없는 쿠키 값. 실제 쿠키가 아닌 가짜 값이다.
UNUSABLE_COOKIES = ["fake값", "fake cookie", "fake\ncookie", "fake\tcookie", "fake;cookie", "fake\x00", "fake\u200b"]


class TestCookieInput:
    """화면에서 입력하거나 .env에 적은 쿠키 값의 처리"""

    @pytest.fixture
    def env_path(self, tmp_path: Path) -> Path:
        path = tmp_path / ".env"
        path.write_text("NID_AUT=old_aut\nNID_SES=old_ses\n", encoding="utf-8")
        return path

    @pytest.fixture
    def auth(self, env_path: Path) -> AuthManager:
        return AuthManager(nid_aut="old_aut", nid_ses="old_ses")

    @staticmethod
    def _saved(env_path: Path) -> tuple:
        saved = Settings(_env_file=str(env_path))
        return saved.nid_aut or "", saved.nid_ses or ""

    @pytest.mark.parametrize(("aut", "ses", "expected"), [
        ("new_aut", "", ("new_aut", "old_ses")),
        ("", "new_ses", ("old_aut", "new_ses")),
        ("  \n", "new_ses", ("old_aut", "new_ses")),
        ("", "", ("", "")),
        (" ", "\n", ("", "")),
        (" new_aut\n", "\r\nnew_ses ", ("new_aut", "new_ses")),
    ])
    def test_update_keeps_the_cookie_left_empty(self, auth, env_path, aut, ses, expected):
        """한쪽만 비었으면 기존 값을 유지하고, 둘 다 비었을 때만 지운다"""
        auth.update_cookies(nid_aut=aut, nid_ses=ses)

        settings = get_settings()
        assert (auth._nid_aut or "", auth._nid_ses or "") == expected
        assert (settings.nid_aut or "", settings.nid_ses or "") == expected
        assert self._saved(env_path) == expected
        assert auth.is_authenticated is all(expected)

    @pytest.mark.parametrize("bad", UNUSABLE_COOKIES)
    def test_update_rejects_unusable_value_without_echoing_it(self, auth, env_path, bad):
        with pytest.raises(ValueError) as exc:
            auth.update_cookies(nid_aut="new_aut", nid_ses=bad)

        assert "NID_SES" in str(exc.value)
        assert "fake" not in str(exc.value)
        assert (auth._nid_aut, auth._nid_ses) == ("old_aut", "old_ses")
        assert self._saved(env_path) == ("old_aut", "old_ses")

    def test_whitespace_in_env_does_not_break_requests(self, env_path):
        """끝 공백이 든 Cookie 헤더는 h11이 거부하며, 그 오류 문구에 쿠키 원문이 들어간다"""
        import h11

        env_path.write_text("NID_AUT=' fake_aut '\nNID_SES=\"fake_ses\\n\"\n", encoding="utf-8")
        with patch("app.engine.auth.get_settings", return_value=Settings(_env_file=str(env_path))):
            headers = AuthManager().get_http_headers()

        assert headers["Cookie"] == "NID_AUT=fake_aut; NID_SES=fake_ses"
        h11.Request(method="GET", target="/", headers=[("Host", "localhost"), ("Cookie", headers["Cookie"])])

    @pytest.mark.parametrize("bad", UNUSABLE_COOKIES)
    def test_unusable_value_in_env_falls_back_to_anonymous(self, caplog, bad):
        """쓸 수 없는 쿠키 때문에 녹화까지 멈추지 않도록 비로그인으로 동작한다"""
        with patch("app.engine.auth.get_settings", return_value=Settings(nid_aut="fake_aut", nid_ses=bad)):
            auth = AuthManager()

        assert auth.is_authenticated is False
        assert "Cookie" not in auth.get_http_headers()
        assert "NID_SES" in caplog.text
        assert "fake" not in caplog.text


class TestCookieApi:
    """쿠키 저장 API"""

    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        import app.main as main_mod
        from app.services.recorder import RecorderService

        (tmp_path / ".env").write_text("NID_AUT=old_aut\nNID_SES=old_ses\n", encoding="utf-8")
        # VOD 엔진까지 띄우지 않고 쿠키 처리만 실제 서비스 코드로 돌린다.
        service = RecorderService.__new__(RecorderService)
        service._auth = AuthManager(nid_aut="old_aut", nid_ses="old_ses")
        monkeypatch.setattr(main_mod, "get_recorder_service", lambda: service)
        client = TestClient(main_mod.app)
        client.auth_manager = service._auth
        return client

    @pytest.mark.parametrize(("aut", "ses", "authenticated"), [
        ("new_aut", "", True),
        ("", "", False),
    ])
    def test_update_reports_real_login_state(self, client, aut, ses, authenticated):
        resp = client.put("/api/settings/cookies", json={"nid_aut": aut, "nid_ses": ses})

        assert resp.status_code == 200
        assert resp.json()["authenticated"] is authenticated
        assert client.auth_manager.is_authenticated is authenticated

    @pytest.mark.parametrize("bad", UNUSABLE_COOKIES)
    def test_unusable_value_is_rejected_with_guidance(self, client, bad):
        resp = client.put("/api/settings/cookies", json={"nid_aut": "new_aut", "nid_ses": bad})

        assert resp.status_code == 400
        assert "NID_SES" in resp.json()["detail"]
        assert "fake" not in resp.text
        assert client.auth_manager._nid_ses == "old_ses"

    def test_env_write_failure_is_reported(self, client, monkeypatch):
        def disk_full(*_args):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(os, "fsync", disk_full)
        resp = client.put("/api/settings/cookies", json={"nid_aut": "new_aut", "nid_ses": "new_ses"})

        assert resp.status_code == 500
        assert ".env" in resp.json()["detail"]

    @pytest.mark.parametrize("bad", UNUSABLE_COOKIES)
    def test_setup_wizard_rejects_unusable_value(self, client, tmp_path, bad):
        resp = client.post(
            "/api/setup/complete",
            json={"download_dir": str(tmp_path / "rec"), "nid_aut": "new_aut", "nid_ses": bad},
        )

        assert resp.status_code == 400
        assert "fake" not in resp.text
        assert not (tmp_path / "rec").exists()

    def test_setup_wizard_saves_trimmed_cookies(self, client, tmp_path):
        resp = client.post(
            "/api/setup/complete",
            json={"download_dir": str(tmp_path / "rec"), "nid_aut": " new_aut\n", "nid_ses": " new_ses "},
        )

        assert resp.status_code == 200
        assert (client.auth_manager._nid_aut, client.auth_manager._nid_ses) == ("new_aut", "new_ses")
        assert (get_settings().nid_aut, get_settings().nid_ses) == ("new_aut", "new_ses")
        assert "NID_AUT=new_aut\nNID_SES=new_ses\n" in (tmp_path / ".env").read_text(encoding="utf-8")
