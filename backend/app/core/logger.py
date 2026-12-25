"""
Rookery: 구조화된 로깅 모듈
표준 logging 모듈 기반. 콘솔 + 파일 동시 출력.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from app.core.errors import mask_secrets


# stderr에 찍히는 줄에서 레벨을 읽어내기 위한 접두어.
# yt-dlp가 "WARNING: ...", "ERROR: ...", "Deprecated Feature: ..." 꼴로 쓰고 여러 라이브러리가 같은 관습을 따른다.
_LEVEL_PREFIXES: tuple[tuple[str, int], ...] = (
    ("CRITICAL:", logging.CRITICAL),
    ("WARNING:", logging.WARNING),
    ("DEPRECATED FEATURE:", logging.WARNING),
    ("ERROR:", logging.ERROR),
    ("DEBUG:", logging.DEBUG),
    ("INFO:", logging.INFO),
)


def _classify_stderr_line(line: str) -> tuple[int, str]:
    """stderr 한 줄에서 로그 레벨과 본문을 뽑는다.

    접두어가 없으면 ERROR로 본다. 레벨 표시 없이 stderr에 쓰는 출력은
    대개 트레이스백처럼 실제로 문제인 것들이기 때문이다.
    """
    stripped = line.lstrip()
    upper = stripped.upper()
    for prefix, level in _LEVEL_PREFIXES:
        if upper.startswith(prefix):
            body = stripped[len(prefix):].strip()
            return level, body or stripped
    return logging.ERROR, line


class _StderrToLogger:
    """sys.stderr를 로거로 리다이렉트하는 래퍼.

    yt-dlp 경고나 파이썬 트레이스백처럼 stderr로 가는 출력을 로거를 통해
    타임스탬프와 함께 기록한다. 줄 앞의 "WARNING:" 같은 접두어로 레벨을 맞춘다 —
    예전에는 전부 ERROR로 찍어서, 정상 기동 메시지까지 에러처럼 보였다.

    재진입 방지가 핵심이다. 콘솔 핸들러가 출력에 실패하면 logging은
    handleError()에서 sys.stderr에 쓰는데, 그 stderr가 다시 이 래퍼이므로
    로거 → 핸들러 실패 → stderr → 로거 … 로 무한 재귀에 빠진다.
    (한국어 Windows 콘솔에서 이모지가 섞인 로그를 찍을 때 실제로 발생했다.)
    """

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._buf = ""
        self._local = threading.local()

    def _emit(self, line: str) -> None:
        """로깅 중 재진입이면 원래 stderr로 직접 내보낸다."""
        if getattr(self._local, "busy", False):
            try:
                sys.__stderr__.write(line + "\n")
            except Exception:
                pass
            return

        level, message = _classify_stderr_line(line)
        self._local.busy = True
        try:
            self._logger.log(level, message)
        except Exception:
            try:
                sys.__stderr__.write(line + "\n")
            except Exception:
                pass
        finally:
            self._local.busy = False

    def write(self, msg: str) -> None:
        self._buf += msg
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._emit(line)

    def flush(self) -> None:
        if self._buf.strip():
            self._emit(self._buf)
        self._buf = ""

    def fileno(self) -> int:  # subprocess 호환성
        return sys.__stderr__.fileno()

    def isatty(self) -> bool:
        try:
            return sys.__stderr__.isatty()
        except Exception:
            return False


class _MaskingFormatter(logging.Formatter):
    """쿠키와 토큰을 가리고 찍는 포맷터.

    예외 문구와 트레이스백에는 라이브러리가 헤더 값을 통째로 담기도 한다. 로그 파일은
    화면에서 내려받아 문의에 첨부하므로, 호출부마다 조심하는 대신 나가는 길목에서 거른다.
    """

    def format(self, record: logging.LogRecord) -> str:
        return mask_secrets(super().format(record))


def _make_formatter() -> logging.Formatter:
    """콘솔·파일·uvicorn 핸들러가 같은 줄 모양을 쓰도록 한곳에서 만든다."""
    return _MaskingFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _make_console_handler() -> logging.StreamHandler:
    """콘솔 핸들러를 만든다.

    Windows 기본 콘솔 코드페이지(cp949 등)는 로그에 쓰이는 이모지를
    인코딩하지 못해 UnicodeEncodeError를 낸다. 스트림을 UTF-8로 바꾸고,
    그마저 안 되면 인코딩 불가 문자를 대체 문자로 흘려보낸다.
    """
    stream = sys.stdout
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            # 파이프로 연결된 경우 등 재설정이 불가능하면 그대로 둔다.
            pass

    return logging.StreamHandler(stream)


def setup_logger(
    name: str = "chzzk",
    *,
    level: int = logging.INFO,
    log_dir: str | None = None,
) -> logging.Logger:
    """구조화된 로거를 생성하고 반환한다.

    Args:
        name: 로거 이름.
        level: 로그 레벨.
        log_dir: 로그 파일 저장 디렉토리. None이면 파일 출력 비활성화.
    """
    logger = logging.getLogger(name)

    # 이미 핸들러가 있으면 중복 추가 방지
    if logger.handlers:
        return logger

    logger.setLevel(level)

    # 핸들러 내부 오류를 stderr로 뱉지 않게 한다 — 위 재진입 문제의 근원이다.
    logging.raiseExceptions = False

    # ── 포맷터 ───────────────────────────────────────────
    fmt = _make_formatter()

    # ── 콘솔 핸들러 ─────────────────────────────────────
    console_handler = _make_console_handler()
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    # ── 파일 핸들러 (선택) ───────────────────────────────
    if log_dir:
        from logging.handlers import TimedRotatingFileHandler

        log_path = Path(log_dir)
        try:
            log_path.mkdir(parents=True, exist_ok=True)

            # service.log 로 통일하고 TimedRotatingFileHandler 적용 (매일 자정 롤링, 7일간 보존)
            file_handler = TimedRotatingFileHandler(
                log_path / "service.log",
                when="midnight",
                interval=1,
                backupCount=7,
                encoding="utf-8",
            )
        except OSError as e:
            # 로그를 남기지 못한다고 녹화까지 못 하게 하지는 않는다.
            logger.warning(f"로그 파일을 열 수 없어 콘솔에만 기록합니다: {e}")
            return logger
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)

    return logger


def _attach_uvicorn_logging(target: logging.Logger) -> None:
    """uvicorn 로그를 우리 로거의 핸들러로 흘려보낸다.

    uvicorn은 기본 설정에서 자기 핸들러로 stderr에 찍는다. 그런데 위
    _StderrToLogger가 stderr를 통째로 가로채므로 "Application startup complete."
    같은 INFO가 ERROR로 둔갑했다. 로그가 온통 ERROR라 진짜 에러를 골라낼 수 없었다.

    uvicorn 쪽에 log_config=None을 넘겨야 uvicorn이 자기 핸들러를 달지 않아
    이 설정이 살아남는다 (backend/run.py, backend/app/main.py 참고).
    """
    # uvicorn.error(기동·종료 메시지)와 uvicorn.asgi는 부모 'uvicorn'으로
    # 전파되므로 부모 한 곳에만 붙이면 된다.
    parent = logging.getLogger("uvicorn")
    parent.handlers = list(target.handlers)
    parent.setLevel(target.level)
    # 나중에 루트에 핸들러가 생기면 같은 줄이 두 번 찍힌다.
    parent.propagate = False

    # 접근 로그는 요청 한 건에 한 줄이다. 프론트가 2초마다 상태를 폴링하므로
    # service.log에 넣으면 하루 수만 줄이 쌓인다 — 지금처럼 콘솔에만 남긴다.
    access_handler = _make_console_handler()
    access_handler.setFormatter(_make_formatter())
    access = logging.getLogger("uvicorn.access")
    access.handlers = [access_handler]
    access.setLevel(target.level)
    access.propagate = False


# ── 기본 로거 인스턴스 ──────────────────────────────────
def _get_default_logger():
    from app.core.config import get_settings, resolve_log_dir
    try:
        settings = get_settings()
        level = logging.DEBUG if settings.debug else logging.INFO
    except Exception:
        level = logging.INFO
    _logger = setup_logger(level=level, log_dir=str(resolve_log_dir()))
    sys.stderr = _StderrToLogger(_logger)  # type: ignore[assignment]
    _attach_uvicorn_logging(_logger)
    return _logger

logger = _get_default_logger()
