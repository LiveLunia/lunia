from asyncio import sleep
from dataclasses import dataclass
from random import uniform
from time import monotonic

from lunia.logging import trace


@dataclass(frozen=True, slots=True)
class PacingConfig:
    enabled: bool = False
    first_delay: float = 0.0
    base_delay: float = 0.5
    chars_per_minute: float = 900
    jitter: float = 0.2
    min_delay: float = 0.0
    max_delay: float = 0.0


DEFAULT_PACING = PacingConfig()


class Pacing:
    """一次响应共享的计时状态，包含所有感知续接。"""

    def __init__(self, config: PacingConfig) -> None:
        self._config = config
        self._started_at = monotonic() if config.enabled else 0.0
        self._last_sent_at: float | None = None

    async def wait(self, text: str) -> None:
        config = self._config
        if not config.enabled:
            return
        chars = len(text)
        if self._last_sent_at is None:
            target = config.first_delay
            since = self._started_at
        else:
            since = self._last_sent_at
            target = config.base_delay + chars * 60 / config.chars_per_minute
            target *= uniform(1 - config.jitter, 1 + config.jitter)
            target = max(config.min_delay, target)
            if config.max_delay:
                target = min(config.max_delay, target)

        elapsed = monotonic() - since
        remaining = max(0.0, target - elapsed)
        trace(
            "  pacing: chars=%d target=%.2fs elapsed=%.2fs wait=%.2fs",
            chars,
            target,
            elapsed,
            remaining,
        )
        if remaining > 0:
            await sleep(remaining)

    def mark_sent(self) -> None:
        if self._config.enabled:
            self._last_sent_at = monotonic()
