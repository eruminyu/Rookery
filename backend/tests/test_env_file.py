"""
test_env_file.py
.env 저장(update_env_file)과 설정 API의 저장 실패 처리 테스트
"""

import errno
import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import utils as core_utils
from app.core.config import Settings, get_settings
from app.core.utils import update_env_file


@pytest.fixture
def env_path(tmp_path: Path) -> Path:
    # conftest가 _get_env_path를 이 경로로 돌려 둔다.
    return tmp_path / ".env"


@pytest.fixture
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


def _reload(env_path: Path) -> Settings:
    """재시작했을 때와 같은 방식으로 .env를 다시 읽는다."""
    return Settings(_env_file=str(env_path))


def _disk_full(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


# ── 재시작 뒤에도 같은 값 ─────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        "D:/녹화 #1/방송",
        "D:\\녹화 #1\\",
        "D:\\new #folder\\table",
        "D:/O'Brien #2",
        "'따옴표'",
        '"큰따옴표"',
        "D:/a\\'b #c",
        "${HOME}",
        "D:/${rec}/방송",
        "D:/${rec:-기본} #1\\",
        "D:/$rec/$$",
        "D:/닫히지 않은 ${rec",
        " 앞뒤 공백 ",
        "#해시로 시작",
        "'",
        "\\",
        "#\\\\",
    ],
)
def test_value_reads_back_unchanged_after_restart(env_path, value):
    env_path.write_text("VOD_FORMAT=mkv\nPORT=8123\n", encoding="utf-8")

    update_env_file({"DOWNLOAD_DIR": value, "RECORDING_QUALITY": "720p"})
    # 다른 설정을 한 번 더 저장해도(파일을 다시 쓰므로) 값이 그대로여야 한다.
    update_env_file({"VOD_FORMAT": "ts"})

    reloaded = _reload(env_path)
    assert reloaded.download_dir == value
    assert (reloaded.vod_format, reloaded.port, reloaded.recording_quality) == ("ts", 8123, "720p")


@pytest.mark.parametrize("value", ["D:\\a #b\\", "D:\\a #b\\\\", " \\"])
def test_quoted_value_never_ends_with_backslash(env_path, value):
    """python-dotenv 1.2.2 이하는 `\\\\'`를 이스케이프된 따옴표로 읽어 다음 줄까지 값으로 삼킨다."""
    update_env_file({"DOWNLOAD_DIR": value})

    line = env_path.read_text(encoding="utf-8").rstrip("\n")
    assert line.endswith("'")
    assert not line[:-1].endswith("\\")


@pytest.mark.parametrize(
    "value",
    [
        "",
        "true",
        "30",
        "./recordings",
        "D:\\녹화 폴더\\방송\\",
        "D:/It's fine",
        "https://discord.com/api/webhooks/1/abc-DEF_9?wait=true#x",
        "<@&1234>",
        "a$b",
    ],
)
def test_plain_value_is_written_without_quotes(env_path, value):
    """manage.sh와 구버전이 읽는 형식이므로 필요할 때만 따옴표를 쓴다."""
    update_env_file({"KEY": value})
    assert env_path.read_text(encoding="utf-8") == f"KEY={value}\n"


# ── 다른 설정 줄을 만들 수 없음 ───────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        "id\nFFMPEG_PATH=calc.exe",
        "id\rFFMPEG_PATH=calc.exe",
        "id\r\nFFMPEG_PATH=calc.exe",
        "id\x0bFFMPEG_PATH=calc.exe",
        "id\x85FFMPEG_PATH=calc.exe",
        "id\u2028FFMPEG_PATH=calc.exe",
        "id\x00",
        "끝에 줄바꿈\n",
        "id\ud800",
    ],
)
def test_control_characters_are_rejected_without_touching_file(env_path, value):
    env_path.write_text("PORT=8123\n", encoding="utf-8")

    with pytest.raises(ValueError) as exc:
        update_env_file({"VOD_FORMAT": "mkv", "TWITCASTING_CLIENT_ID": value})

    assert "TWITCASTING_CLIENT_ID" in str(exc.value)
    assert "id" not in str(exc.value).replace("TWITCASTING_CLIENT_ID", "")
    assert env_path.read_text(encoding="utf-8") == "PORT=8123\n"


# ── 기존 내용 보존 ────────────────────────────────────────


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_comments_order_and_newline_style_are_kept(env_path, newline):
    before = [
        "# 녹화 설정 = 예시",
        "",
        "port=8123",
        "  # 들여쓴 주석",
        "MEMO=a\x0bb\u2028c",
        "DOWNLOAD_DIR=./old",
        "그냥 글",
    ]
    env_path.write_bytes(newline.join(before).encode("utf-8"))

    update_env_file({"DOWNLOAD_DIR": "./new", "VOD_FORMAT": "mkv"})

    after = [*before[:5], "DOWNLOAD_DIR=./new", before[6], "VOD_FORMAT=mkv", ""]
    assert env_path.read_bytes() == newline.join(after).encode("utf-8")


def test_every_duplicate_of_a_key_is_updated(env_path):
    """같은 키가 두 번 있으면 마지막 줄이 이기므로 첫 줄만 바꾸면 저장한 값이 되돌아간다."""
    env_path.write_text("NID_SES=old1\nPORT=8123\nNID_SES=old2\n", encoding="utf-8")

    update_env_file({"NID_SES": "new"})

    assert _reload(env_path).nid_ses == "new"
    assert "old" not in env_path.read_text(encoding="utf-8")


def test_file_with_bom_keeps_its_first_key(env_path):
    env_path.write_bytes("\ufeffDOWNLOAD_DIR=./old\nPORT=8123\n".encode("utf-8"))

    update_env_file({"DOWNLOAD_DIR": "./new"})

    assert env_path.read_bytes() == b"DOWNLOAD_DIR=./new\nPORT=8123\n"


# ── 저장 실패 ─────────────────────────────────────────────


def _leftovers(env_path: Path) -> list[str]:
    return [p.name for p in env_path.parent.iterdir() if p.name.startswith(".env") and p != env_path]


def test_disk_full_keeps_previous_file_and_raises(env_path, monkeypatch):
    env_path.write_text("DOWNLOAD_DIR=./old\n", encoding="utf-8")
    monkeypatch.setattr(os, "fsync", _disk_full)

    with pytest.raises(OSError):
        update_env_file({"DOWNLOAD_DIR": "./new"})

    assert env_path.read_text(encoding="utf-8") == "DOWNLOAD_DIR=./old\n"
    assert _leftovers(env_path) == []


def test_file_that_cannot_be_read_is_reported(env_path):
    # 메모장에서 ANSI로 저장한 파일. 덮어쓰면 사용자가 적은 값이 사라진다.
    original = "DOWNLOAD_DIR=D:/녹화\n".encode("cp949")
    env_path.write_bytes(original)

    with pytest.raises(OSError):
        update_env_file({"VOD_FORMAT": "mkv"})

    assert env_path.read_bytes() == original


@pytest.mark.parametrize("code", [errno.EBUSY, errno.EACCES])
def test_overwrites_in_place_when_file_cannot_be_replaced(env_path, monkeypatch, code):
    """.env만 따로 마운트했거나 다른 프로그램이 열어 둔 파일은 바꿔치기할 수 없다."""
    env_path.write_text("DOWNLOAD_DIR=./old-long-long-value\n", encoding="utf-8")

    def refuse(*_args, **_kwargs):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(os, "replace", refuse)
    update_env_file({"DOWNLOAD_DIR": "./new"})

    assert env_path.read_text(encoding="utf-8") == "DOWNLOAD_DIR=./new\n"
    assert _leftovers(env_path) == []


def test_saves_while_another_program_has_the_file_open(env_path):
    env_path.write_text("PORT=8123\n", encoding="utf-8")
    with open(env_path, encoding="utf-8"):
        update_env_file({"PORT": "8124"})
    assert _reload(env_path).port == 8124


def test_in_place_overwrite_restores_original_when_it_fails(env_path, monkeypatch):
    env_path.write_text("DOWNLOAD_DIR=./old\n", encoding="utf-8")

    def refuse(*_args, **_kwargs):
        # 임시 파일은 이미 다 썼으므로 그다음 fsync(제자리 쓰기)부터 실패시킨다.
        monkeypatch.setattr(os, "fsync", _disk_full)
        raise OSError(errno.EBUSY, "Device or resource busy")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        update_env_file({"DOWNLOAD_DIR": "./a-much-longer-path-than-before"})

    assert env_path.read_text(encoding="utf-8") == "DOWNLOAD_DIR=./old\n"


@pytest.mark.skipif(os.name == "nt", reason="POSIX 권한과 심볼릭 링크")
def test_permissions_and_symlink_are_kept(env_path, tmp_path):
    update_env_file({"PORT": "8123"})
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600

    env_path.chmod(0o640)
    update_env_file({"PORT": "8124"})
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o640

    real = tmp_path / "conf" / "rookery.env"
    real.parent.mkdir()
    env_path.rename(real)
    env_path.symlink_to(real)
    update_env_file({"PORT": "8125"})
    assert env_path.is_symlink()
    assert real.read_text(encoding="utf-8") == "PORT=8125\n"


# ── 설정 API ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("put", "/api/settings/general", {"monitor_interval": 45}),
        ("put", "/api/settings/download", {"keep_download_parts": True, "max_record_retries": 7}),
        ("put", "/api/settings/vod", {"vod_max_concurrent": 4}),
        ("put", "/api/settings/chat", {"chat_archive_enabled": False}),
        ("put", "/api/settings/discord", {"discord_notify_ttl": 120}),
        ("put", "/api/platforms/settings/twitcasting", {"client_id": "id", "client_secret": "secret"}),
        ("post", "/api/setup/complete", {"download_dir": "."}),
    ],
)
def test_api_reports_env_write_failure(client, env_path, monkeypatch, method, path, body):
    env_path.write_text("PORT=8123\n", encoding="utf-8")
    monkeypatch.setattr(os, "fsync", _disk_full)

    resp = getattr(client, method)(path, json=body)

    assert resp.status_code == 500
    assert ".env" in resp.json()["detail"]
    assert env_path.read_text(encoding="utf-8") == "PORT=8123\n"


def test_cookie_file_api_reports_env_write_failure(client, tmp_path, monkeypatch):
    import app.api.platforms as platforms_mod

    monkeypatch.setattr(platforms_mod, "_COOKIE_SAVE_PATH", tmp_path / "x_cookies.txt")
    monkeypatch.setattr(os, "fsync", _disk_full)

    resp = client.post("/api/platforms/x/cookie", files={"file": ("c.txt", b"# cookies", "text/plain")})

    assert resp.status_code == 500
    assert ".env" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("path", "constant"),
    [
        ("/api/platforms/x/cookie", "_COOKIE_SAVE_PATH"),
        ("/api/platforms/youtube/cookie", "_YOUTUBE_COOKIE_SAVE_PATH"),
    ],
)
def test_cookie_file_is_kept_when_env_write_fails(client, env_path, tmp_path, monkeypatch, path, constant):
    """바뀐 것이 없다고 안내하므로 쿠키 파일도 남아 있어야 한다."""
    import app.api.platforms as platforms_mod

    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# cookies", encoding="utf-8")
    monkeypatch.setattr(platforms_mod, constant, cookie_file)
    env_path.write_text("PORT=8123\n", encoding="utf-8")
    monkeypatch.setattr(os, "fsync", _disk_full)

    resp = client.delete(path)

    assert resp.status_code == 500
    assert "바뀌지 않았습니다" in resp.json()["detail"]
    assert cookie_file.exists()


def test_general_setting_still_applies_when_env_write_fails(client, tmp_path, monkeypatch):
    """디스크가 가득 찼을 때 저장 경로를 다른 드라이브로 옮겨 녹화를 살릴 수 있어야 한다."""
    monkeypatch.setattr(os, "fsync", _disk_full)
    target = str(tmp_path / "다른 드라이브")

    resp = client.put("/api/settings/general", json={"download_dir": target})

    assert resp.status_code == 500
    assert get_settings().download_dir == target
    assert "다시 시작하면" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("put", "/api/platforms/settings/twitcasting", {"client_id": "x\nFFMPEG_PATH=calc.exe", "client_secret": "s"}),
        ("put", "/api/settings/discord", {"discord_notify_ttl": 120, "discord_mention_target": "@a\nFFMPEG_PATH=calc.exe"}),
        ("put", "/api/settings/discord", {"discord_notify_ttl": 120, "discord_mention_events": ["a\nFFMPEG_PATH=calc.exe"]}),
        ("put", "/api/settings/general", {"monitor_interval": 45, "vod_external_dir": "sub\nFFMPEG_PATH=calc.exe"}),
        ("post", "/api/setup/complete", {"download_dir": "sub\nFFMPEG_PATH=calc.exe"}),
    ],
)
def test_api_rejects_injected_lines_before_changing_anything(
    client, env_path, tmp_path, monkeypatch, method, path, body
):
    env_path.write_text("PORT=8123\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    settings = get_settings()
    before = settings.model_dump()

    resp = getattr(client, method)(path, json=body)

    assert resp.status_code == 400
    assert "calc.exe" not in resp.text
    assert env_path.read_text(encoding="utf-8") == "PORT=8123\n"
    assert get_settings() is settings and settings.model_dump() == before
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("sub")] == []


def test_api_trims_whitespace_around_saved_values(client, env_path):
    """예전에는 다시 읽을 때 앞뒤 공백이 사라졌다. 이제 그대로 읽히므로 저장할 때 지워야 한다."""
    client.put("/api/platforms/settings/twitcasting", json={"client_id": " id ", "client_secret": "secret\n"})
    client.put("/api/settings/discord", json={"discord_bot_token": " token\n", "discord_notification_channel_id": " 123 "})

    reloaded = _reload(env_path)
    assert (reloaded.twitcasting_client_id, reloaded.twitcasting_client_secret) == ("id", "secret")
    assert (reloaded.discord_bot_token, reloaded.discord_notification_channel_id) == ("token", "123")
    # 재시작 전에도 같은 값이어야 한다.
    assert get_settings().discord_bot_token == "token"
    assert get_settings().discord_notification_channel_id == "123"
