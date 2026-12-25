"""
Rookery: 공통 유틸리티
중복 방지를 위한 공용 헬퍼 함수 모음.
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

from app.core.config import resolve_env_path
from app.core.logger import logger


def _get_env_path() -> Path:
    """설정을 쓸 .env 경로. 규칙은 config.resolve_env_path 한 곳에 있다.

    테스트가 이 이름을 통째로 갈아끼워 임시 파일로 돌리므로 함수는 남겨 둔다.
    """
    return resolve_env_path()


def extract_channel_id(channel_id: str) -> str:
    """치지직 URL 또는 순수 채널 ID에서 채널 ID만 추출한다.

    지원 형식:
        - https://chzzk.naver.com/live/CHANNEL_ID
        - https://chzzk.naver.com/CHANNEL_ID
        - CHANNEL_ID (순수 ID)
    """
    channel_id = channel_id.strip()
    if "chzzk.naver.com/" in channel_id:
        channel_id = channel_id.rstrip("/").split("/")[-1].split("?")[0]
    return channel_id


def extract_twitcasting_id(value: str) -> str:
    """TwitCasting URL 또는 순수 유저 ID에서 유저 ID만 추출한다.

    지원 형식:
        - https://twitcasting.tv/someuser
        - https://twitcasting.tv/someuser/movie/123456
        - someuser (순수 ID)
    """
    value = value.strip().rstrip("/")
    if "twitcasting.tv/" in value:
        # path의 첫 번째 세그먼트가 유저 ID
        path = value.split("twitcasting.tv/", 1)[1]
        value = path.split("/")[0].split("?")[0]
    return value


def extract_x_id(value: str) -> str:
    """X URL 또는 순수 유저 ID에서 유저 ID만 추출한다.

    지원 형식:
        - https://x.com/someuser
        - https://twitter.com/someuser
        - @someuser (@핸들)
        - someuser (순수 ID, 숫자 numeric ID도 그대로 통과)
    """
    value = value.strip().rstrip("/")
    for domain in ("x.com/", "twitter.com/"):
        if domain in value:
            path = value.split(domain, 1)[1]
            value = path.split("/")[0].split("?")[0]
            break
    # @핸들 처리
    value = value.lstrip("@")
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

    lower = value.lower()

    # 1) channel/UC... 형식 주소 파싱
    if "youtube.com/channel/" in lower:
        idx = lower.find("youtube.com/channel/") + len("youtube.com/channel/")
        extracted = value[idx:].split("/")[0].split("?")[0]
        if not extracted or any(c.isspace() for c in extracted):
            raise ValueError("올바른 유튜브 채널 URL(/channel/UC...)이 아닙니다.")
        return extracted

    # 2) youtube.com/@username 형식 주소 파싱
    if "youtube.com/@" in lower:
        idx = lower.find("youtube.com/@") + len("youtube.com/@")
        handle_body = value[idx:].split("/")[0].split("?")[0]
        if not handle_body or any(c.isspace() for c in handle_body):
            raise ValueError("올바른 유튜브 핸들 URL(@username)이 아닙니다.")
        return "@" + handle_body

    # /live/, /watch?v=, youtu.be/ 같은 비채널 URL을 @https://... 로 감싸 오등록하지 않도록 막는다.
    if "://" in value or "youtube.com/" in lower or "youtu.be/" in lower:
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

    기존 키는 덮어쓰고, 없는 키는 끝에 추가한다.
    """
    env_path = _get_env_path()
    if not env_path.exists():
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.touch(exist_ok=True)

    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
        remaining = dict(updates)
        new_lines: list[str] = []

        for line in lines:
            if line.strip().startswith("#") or "=" not in line:
                new_lines.append(line)
                continue

            key = line.split("=", 1)[0].strip().upper()

            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
            else:
                new_lines.append(line)

        # 파일에 없던 새 키 추가
        for key, val in remaining.items():
            new_lines.append(f"{key}={val}")

        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    except Exception as e:
        logger.error(f".env 파일 업데이트 실패: {e}")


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

