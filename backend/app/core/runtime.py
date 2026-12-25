"""
앱이 어떤 형태로 실행되는지 판단한다.

- exe: PyInstaller로 묶은 Rookery.exe
- zip: 공식 파이썬을 Rookery.exe라는 이름으로 넣은 묶음. 서명된 실행 파일이라 스마트 앱 컨트롤이
  켜진 윈도우에서도 실행된다.
- 그 밖: 소스에서 실행 (Linux, macOS, 개발 환경)

값을 상수로 두지 않는 것은 테스트가 실행 형태를 바꿔 가며 확인하기 때문이다.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_exe() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_zip() -> bool:
    """zip에 든 sitecustomize.py가 파이썬이 켜질 때마다 표시해 둔다."""
    return bool(getattr(sys, "rookery_zip", False))


def is_packaged() -> bool:
    """내려받아 바로 쓰는 배포본인지."""
    return is_exe() or is_zip()


def app_dir() -> Path:
    """설정과 데이터, bin/을 두는 폴더. 배포본은 실행 파일 옆, 소스는 프로젝트 루트다."""
    if is_packaged():
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[3]
