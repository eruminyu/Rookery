"""
Rookery: 공통 유틸리티
중복 방지를 위한 공용 헬퍼 함수 모음.
"""

from __future__ import annotations

import errno
import os
import re
import secrets
import stat
import subprocess
import threading
import unicodedata
from contextlib import suppress
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit

from app.core.config import resolve_env_path
from app.core.logger import logger


def _get_env_path() -> Path:
    """설정을 쓸 .env 경로. 규칙은 config.resolve_env_path 한 곳에 있다.

    테스트가 이 이름을 통째로 갈아끼워 임시 파일로 돌리므로 함수는 남겨 둔다.
    """
    return resolve_env_path()


def _channel_url_path(value: str, *hosts: str) -> Optional[list[str]]:
    """주소면 경로 조각 목록을, 주소가 아니면(순수 ID) None을 반환한다.

    문자열에 도메인이 들어 있는지만 보면 netflix.com도 `x.com/`으로 통과하므로
    실제 호스트로 판정한다. 다른 사이트의 주소는 빈 목록이다.
    """
    has_scheme = "://" in value
    try:
        parts = urlsplit(value if has_scheme else f"https://{value}")
        host = (parts.hostname or "").rstrip(".")
        path = parts.path
    except ValueError:
        host = path = ""
    if any(host == known or host.endswith(f".{known}") for known in hosts):
        # urlsplit은 줄바꿈을 지우고 앞뒤를 이어 붙이므로 공백이 섞인 주소는 받지 않는다.
        if any(ch.isspace() for ch in value):
            return []
        return [part for part in path.split("/") if part]
    return [] if has_scheme or "/" in value else None


def extract_channel_id(channel_id: str) -> str:
    """치지직 URL 또는 순수 채널 ID에서 채널 ID만 추출한다.

    지원 형식:
        - https://chzzk.naver.com/live/CHANNEL_ID
        - https://chzzk.naver.com/CHANNEL_ID
        - https://chzzk.naver.com/CHANNEL_ID/videos (하위 페이지, ?쿼리, #해시)
        - CHANNEL_ID (순수 ID)

    Raises:
        ValueError: 비어 있거나 채널 주소가 아닐 때.
    """
    channel_id = channel_id.strip()
    path = _channel_url_path(channel_id, "chzzk.naver.com")
    if path is not None:
        on_live_page = path[:1] == ["live"]
        channel_id = "".join(path[1:2] if on_live_page else path[:1])
        # 채널 ID(32자리 16진수)에는 숫자가 늘 섞여 있다. 숫자가 없는 첫 조각은
        # lives·video·category 같은 페이지 이름이다.
        looks_like_id = on_live_page or re.search(r"\d", channel_id)
        if not looks_like_id or not re.fullmatch(r"[0-9A-Za-z_-]+", channel_id):
            channel_id = ""
    if not channel_id:
        raise ValueError(
            "치지직 채널 주소(https://chzzk.naver.com/채널ID 또는 /live/채널ID)나 "
            "채널 ID를 입력해 주세요."
        )
    return channel_id


def extract_twitcasting_id(value: str) -> str:
    """TwitCasting URL 또는 순수 유저 ID에서 유저 ID만 추출한다.

    지원 형식:
        - https://twitcasting.tv/someuser
        - https://twitcasting.tv/someuser/movie/123456
        - someuser (순수 ID)

    Raises:
        ValueError: 비어 있거나 채널 주소가 아닐 때.
    """
    value = value.strip().rstrip("/")
    path = _channel_url_path(value, "twitcasting.tv")
    if path is not None:
        # path의 첫 번째 세그먼트가 유저 ID. developer.php 같은 사이트 페이지는 점이 있어 걸러진다.
        value = unquote("".join(path[:1]))
        if not re.fullmatch(r"[0-9A-Za-z_:-]+", value):
            value = ""
    if not value:
        raise ValueError(
            "TwitCasting 채널 주소(https://twitcasting.tv/아이디)나 아이디를 입력해 주세요."
        )
    return value


# 사용자 이름과 같은 자리에 오는 X 페이지 이름 (/i/spaces/..., /search?q=... 등)
_X_PAGES = {
    "i", "home", "explore", "search", "hashtag", "notifications", "messages", "settings",
    "compose", "intent", "share", "login", "logout", "signup", "tos", "privacy", "jobs",
}


def extract_x_id(value: str) -> str:
    """X URL 또는 순수 유저 ID에서 유저 ID만 추출한다.

    지원 형식:
        - https://x.com/someuser
        - https://twitter.com/someuser
        - @someuser (@핸들)
        - someuser (순수 ID, 숫자 numeric ID도 그대로 통과)

    Raises:
        ValueError: 비어 있거나 사용자 주소가 아닐 때 (Space 공유 주소 등).
    """
    value = value.strip().rstrip("/")
    path = _channel_url_path(value, "x.com", "twitter.com")
    if path is not None:
        value = "".join(path[:1])
        if value.lower() in _X_PAGES or not re.fullmatch(r"@?[0-9A-Za-z_]+", value):
            value = ""
    # @핸들 처리
    value = value.lstrip("@")
    if not value:
        raise ValueError(
            "X 사용자 주소(https://x.com/아이디)나 @아이디를 입력해 주세요. "
            "Space 공유 주소로는 채널을 등록할 수 없습니다."
        )
    return value


def extract_youtube_id(value: str) -> str:
    """유튜브 URL 또는 순수 채널 ID/핸들에서 고유 식별자만 추출한다.

    지원 형식:
        - https://www.youtube.com/@username
        - https://www.youtube.com/@username/live
        - https://www.youtube.com/channel/UC-9-kyTE8y5JhEl5xWd-R4A
        - @username
        - UC-9-kyTE8y5JhEl5xWd-R4A
    """
    value = value.strip().rstrip("/")
    if not value:
        raise ValueError("유튜브 채널 URL, @핸들 또는 UC... 채널 ID를 입력해 주세요.")

    path = _channel_url_path(value, "youtube.com", "youtu.be", "youtube-nocookie.com")
    if path is not None:
        first = "".join(path[:1])

        # 1) channel/UC... 형식 주소 파싱
        if first.lower() == "channel":
            if len(path) < 2:
                raise ValueError("올바른 유튜브 채널 URL(/channel/UC...)이 아닙니다.")
            return path[1]

        # 2) youtube.com/@username 형식 주소 파싱
        if first.startswith("@"):
            if len(first) < 2:
                raise ValueError("올바른 유튜브 핸들 URL(@username)이 아닙니다.")
            return first

        # /live/, /watch?v=, youtu.be/ 같은 비채널 URL을 @https://... 로 감싸 오등록하지 않도록 막는다.
        raise ValueError(
            "채널 URL이 아닌 유튜브 주소입니다. "
            "채널 URL(@핸들 또는 /channel/UC...)이나 핸들을 입력해 주세요."
        )

    # 채널 표시명에는 공백이 섞이므로 핸들로 오인해 등록하지 않는다.
    if any(c.isspace() for c in value):
        raise ValueError(
            "유튜브 채널 표시명이 아닌 @핸들, /channel/UC... ID 또는 채널 URL을 입력해 주세요."
        )

    # 3) @username 핸들이나 UC... 채널 ID가 직접 들어온 경우
    if value.startswith("@"):
        if len(value) == 1:
            raise ValueError("올바른 유튜브 @핸들을 입력해 주세요.")
        return value
    if value.startswith("UC") and len(value) == 24:
        return value
    # @가 없는데 일반 핸들 이름으로 추정되는 경우 자동으로 @ 붙여주기
    if not value.startswith("UC"):
        return "@" + value

    return value


# Windows는 파일명 길이를 글자 수로, 그 밖의 OS는 UTF-8 바이트로 잰다(보통 255바이트).
_FILENAME_LIMIT_IN_BYTES = os.name != "nt"
# `.ts`, `.jsonl`, `.mp4.part-Frag123.part` 같은 접미사가 붙을 자리를 남긴 값.
_MAX_FILENAME_BYTES = 200


def clean_filename(name: str, max_length: int = 150) -> str:
    """파일명에서 사용할 수 없는 특수문자를 제거한다.

    한글은 한 글자가 3바이트라 150자로 잘라도 Linux에서는 파일을 만들지 못한다.
    그런 환경에서는 바이트 상한을 함께 적용한다.

    Args:
        name: 원본 파일명.
        max_length: 최대 길이 (기본 150자).

    Returns:
        정제된 파일명.
    """
    # Windows 파일명 금지 문자: \ / : * ? " < > |
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", name)
    cleaned = cleaned.strip()[:max_length]
    if _FILENAME_LIMIT_IN_BYTES:
        # 글자 중간에서 잘린 바이트는 decode의 ignore가 버린다.
        cleaned = cleaned.encode("utf-8", "ignore")[:_MAX_FILENAME_BYTES].decode("utf-8", "ignore")
    return cleaned


# python-dotenv와 같은 기준으로 줄을 나눈다. str.splitlines()는 U+2028 같은 문자에서도 잘라
# 사용자가 적은 줄을 둘로 쪼갠다.
_ENV_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")

# 따옴표 없이 쓰면 다르게 읽히는 값: 앞뒤 공백, 맨 앞의 따옴표, 공백 뒤의 #(주석으로 잘린다)
_ENV_NEEDS_QUOTES = re.compile(r"\A[\s'\"]|\s#|\s\Z")

# 바꿔치기는 막혀도 제자리 쓰기는 될 수 있는 오류: .env만 따로 마운트한 경우(EBUSY),
# 폴더에 쓰기 권한이 없는 경우, Windows에서 다른 프로그램이 파일을 열어 둔 경우(EACCES)
_ENV_REPLACE_REFUSED = (errno.EBUSY, errno.EACCES, errno.EPERM, errno.EROFS)

_env_lock = threading.Lock()


def ensure_env_safe(name: str, value: str) -> None:
    """.env 한 줄에 담을 수 없는 값이면 ValueError를 낸다.

    줄바꿈을 그대로 쓰면 뒷부분이 다른 설정 줄(FFMPEG_PATH 등)로 읽힌다.
    비밀값일 수 있으므로 오류 문구에 값은 넣지 않는다.
    """
    # Cc: 제어 문자, Zl·Zp: 유니코드 줄 구분자, Cs: UTF-8로 쓸 수 없는 짝 없는 서로게이트
    if any(unicodedata.category(ch) in ("Cc", "Zl", "Zp", "Cs") for ch in value):
        raise ValueError(f"{name} 값에 줄바꿈 같은 제어 문자가 들어 있어 저장할 수 없습니다.")


def _format_env_value(value: str) -> str:
    """다시 읽었을 때 같은 값이 되는 .env 표기를 만든다.

    단순한 값은 따옴표 없이 둔다. manage.sh와 구버전이 그 형식을 읽는다.
    """
    quoted = _ENV_NEEDS_QUOTES.search(value) is not None
    if quoted:
        value = value.replace("\\", "\\\\").replace("'", "\\'")
    # python-dotenv는 작은따옴표 안에서도 ${이름}을 환경 변수로 바꾼다.
    # 이름이 빈 변수의 기본값으로 `$`를 내보내면 원래 글자가 남는다.
    value = value.replace("${", "${:-$}{")
    if not quoted:
        return value
    # python-dotenv 1.2.2 이하는 끝의 `\\'`를 이스케이프된 따옴표로 보고 다음 줄까지 삼킨다.
    if value.endswith("\\"):
        value = value[:-2] + "${:-\\\\}"
    return f"'{value}'"


def _overwrite_in_place(path: Path, data: bytes) -> None:
    """파일을 제자리에서 고친다. 쓰다가 실패하면 원래 내용으로 되돌린다."""
    with open(path, "r+b", buffering=0) as f:
        original = f.readall()

        def rewrite(content: bytes) -> None:
            f.seek(0)
            rest = memoryview(content)
            while rest:
                rest = rest[f.write(rest):]
            f.truncate()
            os.fsync(f.fileno())

        try:
            rewrite(data)
        except OSError:
            rewrite(original)
            raise


def _write_env_file(path: Path, data: bytes) -> None:
    """임시 파일에 다 쓴 뒤 바꿔치기한다.

    제자리에 바로 쓰면 디스크가 가득 찼을 때 비워진 파일만 남아 모든 설정이 사라진다.
    """
    current = path.stat() if path.exists() else None
    if current is not None and not os.access(path, os.W_OK):
        # 바꿔치기는 폴더 권한만 있으면 되므로, 일부러 읽기 전용으로 둔 파일은 여기서 걸러야 한다.
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))

    # 비정상 종료로 남더라도 커밋되지 않게 .gitignore의 `.env.*.local`에 걸리는 이름을 쓴다.
    tmp = path.with_name(f".env.{secrets.token_hex(4)}.local")
    try:
        # 토큰과 쿠키가 들어 있으므로 처음부터 소유자만 읽을 수 있게 만든다.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if current is not None:
            if os.name != "nt":
                os.chown(tmp, current.st_uid, current.st_gid)
            os.chmod(tmp, stat.S_IMODE(current.st_mode))
        os.replace(tmp, path)
    except OSError as e:
        if current is None or e.errno not in _ENV_REPLACE_REFUSED:
            raise
        _overwrite_in_place(path, data)
    finally:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)


def reserve_path(path: Path) -> Path:
    """다른 파일과 겹치지 않는 경로를 골라 빈 파일로 선점한다.

    ffmpeg는 묻지 않고 덮어쓰고, POSIX의 이름 바꾸기도 마찬가지다. 같은 이름의 다른 영상이
    사라지지 않게 " (2)"를 붙여 피한다. 확인과 생성을 한 번에 해야 동시에 시작한 작업끼리
    같은 이름을 고르지 않는다.
    """
    candidate = path
    number = 1
    while True:
        try:
            candidate.touch(exist_ok=False)
            return candidate
        except FileExistsError:
            number += 1
            candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")


def update_env_file(updates: dict[str, str]) -> None:
    """updates 딕셔너리의 키-값을 .env 파일에 반영한다.

    기존 키는 덮어쓰고, 없는 키는 끝에 추가한다. 실패하면 파일은 이전 내용 그대로다.

    Raises:
        ValueError: 값에 줄바꿈 같은 제어 문자가 있을 때.
        OSError: 파일을 읽거나 쓰지 못했을 때.
    """
    for key, value in updates.items():
        ensure_env_safe(key, value)
    formatted = {key: _format_env_value(value) for key, value in updates.items()}

    with _env_lock:
        try:
            # 링크를 따라가지 않으면 바꿔치기할 때 링크가 일반 파일이 된다.
            env_path = Path(os.path.realpath(_get_env_path()))
            env_path.parent.mkdir(parents=True, exist_ok=True)
            before = env_path.read_bytes() if env_path.exists() else b""
            try:
                # BOM이 남으면 구버전 python-dotenv가 첫 줄의 키를 알아보지 못한다.
                text = before.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise OSError(f"UTF-8 파일이 아닙니다: {env_path}") from None

            newline = "\r\n" if "\r\n" in text else "\n" if "\n" in text else os.linesep
            missing = dict(formatted)
            new_lines: list[str] = []
            for line in _ENV_LINE.findall(text):
                body = line.rstrip("\r\n")
                key = body.split("=", 1)[0].strip().upper()
                # 같은 키가 여러 번 있으면 마지막 줄이 이기므로 모두 바꾼다.
                if "=" in body and key in formatted:
                    line = f"{key}={formatted[key]}{line[len(body):]}"
                    missing.pop(key, None)
                new_lines.append(line)

            if new_lines and not new_lines[-1].endswith(("\r", "\n")):
                new_lines[-1] += newline
            # 파일에 없던 새 키 추가
            new_lines += [f"{key}={value}{newline}" for key, value in missing.items()]

            after = "".join(new_lines).encode("utf-8")
            if after != before:
                _write_env_file(env_path, after)
        except OSError as e:
            logger.error(f".env 파일 업데이트 실패: {e}")
            raise


@lru_cache(maxsize=1)
def get_ffmpeg_version(ffmpeg_path: Optional[str] = None) -> tuple[int, int, int]:
    """FFmpeg 버전을 (major, minor, patch) 튜플로 반환한다.

    ffmpeg -version 출력에서 버전 숫자를 파싱한다.
    파싱 실패 시 (0, 0, 0)을 반환하여 옵션이 안전하게 생략되도록 한다.

    Args:
        ffmpeg_path: ffmpeg 실행 파일 경로. None이면 PATH에서 탐색.

    Returns:
        (major, minor, patch) 정수 튜플. 예: (7, 1, 1) 또는 (8, 0, 0)
    """
    cmd = ffmpeg_path or "ffmpeg"
    try:
        result = subprocess.run(
            [cmd, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        # 첫 번째 줄: "ffmpeg version 7.1.1 Copyright ..."
        first_line = result.stdout.splitlines()[0] if result.stdout else ""
        match = re.search(r"version\s+(\d+)\.(\d+)(?:\.(\d+))?", first_line)
        if match:
            major = int(match.group(1))
            minor = int(match.group(2))
            patch = int(match.group(3)) if match.group(3) else 0
            logger.debug(f"FFmpeg 버전 감지: {major}.{minor}.{patch}")
            return (major, minor, patch)
    except Exception as e:
        logger.warning(f"FFmpeg 버전 감지 실패: {e}")
    return (0, 0, 0)


def ffmpeg_supports_extension_picky(ffmpeg_path: Optional[str] = None) -> bool:
    """`-extension_picky` 옵션이 필요한 버전인지 판단한다.

    extension_picky는 ffmpeg 7.1.1에서 엄격해진 보안 패치로,
    Chzzk CDN의 .m4v 확장자 세그먼트를 거부하는 문제를 일으킨다.
    7.1.1 이상 버전에서만 `-extension_picky 0` 옵션이 필요하다.

    Returns:
        True이면 `--extension_picky 0` 옵션 추가가 필요함.
    """
    major, minor, patch = get_ffmpeg_version(ffmpeg_path)
    # 7.1.1+ 또는 8.0+ 이상
    if major >= 8:
        return True
    if major == 7 and minor >= 2:
        return True
    if major == 7 and minor == 1 and patch >= 1:
        return True
    return False

