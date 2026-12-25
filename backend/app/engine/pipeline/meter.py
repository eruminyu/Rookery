"""저장 중인 파일의 크기로 수신 속도와 멈춤을 재는 도구."""

from __future__ import annotations

import time
from collections import deque


class TransferMeter:
    """주기적으로 받은 파일 크기에서 속도·수신 시간·멈춘 횟수를 계산한다."""

    #: 속도를 평균 내는 구간(초). HLS는 조각 단위로 몰아 쓰기 때문에
    #: 직전 값과만 비교하면 정상 녹화에서도 0과 최댓값을 오간다.
    WINDOW = 10.0

    def __init__(self) -> None:
        self.size = 0
        self.idle_ticks = 0
        self._samples: deque[tuple[float, int]] = deque()
        self._first_growth: float | None = None
        self._last_growth: float | None = None

    def update(self, size: int) -> None:
        """지금 파일 크기를 반영한다."""
        now = time.monotonic()
        if size > self.size:
            if self._first_growth is None:
                self._first_growth = now
            self._last_growth = now
            self.idle_ticks = 0
        else:
            # 시각 차이 대신 횟수를 센다. 절전에서 깨어난 직후를 오래 멈춘 것으로 오인하지 않는다.
            self.idle_ticks += 1
        self.size = size

        self._samples.append((now, size))
        while len(self._samples) > 2 and now - self._samples[1][0] >= self.WINDOW:
            self._samples.popleft()

    def stop(self) -> None:
        """녹화가 끝난 뒤 마지막 속도가 화면에 계속 남지 않게 지운다."""
        self._samples.clear()

    @property
    def active_seconds(self) -> float:
        """데이터가 들어온 첫 시점부터 마지막 시점까지의 시간."""
        if self._first_growth is None or self._last_growth is None:
            return 0.0
        return self._last_growth - self._first_growth

    @property
    def _bytes_per_second(self) -> float:
        if len(self._samples) < 2:
            return 0.0
        (start, first), (end, last) = self._samples[0], self._samples[-1]
        return max(0.0, (last - first) / (end - start)) if end > start else 0.0

    @property
    def speed_mb(self) -> float:
        """수신 속도 (MB/s)."""
        return self._bytes_per_second / (1024 * 1024)

    @property
    def bitrate_kbps(self) -> float:
        """비트레이트 (kbps)."""
        return self._bytes_per_second * 8 / 1000
