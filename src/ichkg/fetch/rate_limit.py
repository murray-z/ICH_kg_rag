"""按主机限速。"""

from __future__ import annotations

import time
from collections.abc import Callable


class HostRateLimiter:
    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.min_interval = max(0.0, min_interval)
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> float:
        """必要时休眠，返回实际等待秒数。"""
        now = self._clock()
        last = self._last.get(host)
        delay = 0.0
        if last is not None:
            delay = max(0.0, self.min_interval - (now - last))
            if delay:
                self._sleep(delay)
                now = self._clock()
        self._last[host] = now
        return delay
