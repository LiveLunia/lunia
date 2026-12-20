import asyncio
from unittest.mock import AsyncMock, Mock, call

import pytest

from lunia.actor import pacing
from lunia.actor.pacing import Pacing, PacingConfig


def test_disabled_skips_timing(monkeypatch):
    clock = Mock()
    monkeypatch.setattr(pacing, "monotonic", clock)
    timer = Pacing(PacingConfig(first_delay=10))
    asyncio.run(timer.wait("第一条"))
    timer.mark_sent()
    asyncio.run(timer.wait("第二条"))
    clock.assert_not_called()


@pytest.mark.parametrize("elapsed", [0, 1.5, 2, 3])
def test_first_delay(monkeypatch, elapsed):
    sleep = AsyncMock()
    monkeypatch.setattr(pacing, "sleep", sleep)
    monkeypatch.setattr(pacing, "monotonic", Mock(side_effect=[10, 10 + elapsed]))
    timer = Pacing(PacingConfig(enabled=True, first_delay=2, min_delay=10))
    asyncio.run(timer.wait("第一条" * 100))
    assert sleep.await_args_list == ([call(2 - elapsed)] if elapsed < 2 else [])


@pytest.mark.parametrize(
    ("chars", "elapsed", "expected"),
    [
        (3, 0, 0.7),
        (15, 0, 1.5),
        (30, 0, 2.5),
        (60, 0, 4.5),
        (30, 2, 0.5),
        (30, 3, 0),
        (900, 0, 60.5),
    ],
)
def test_interval(monkeypatch, chars, elapsed, expected):
    sleep = AsyncMock()
    monkeypatch.setattr(pacing, "sleep", sleep)
    monkeypatch.setattr(pacing, "monotonic", Mock(side_effect=[0, 10, 10 + elapsed]))
    timer = Pacing(PacingConfig(enabled=True, jitter=0))
    timer.mark_sent()
    asyncio.run(timer.wait("字" * chars))
    assert sleep.await_args_list == ([call(expected)] if expected else [])


@pytest.mark.parametrize(
    ("factor", "minimum", "maximum", "expected"),
    [(0.8, 0, 0, 2), (1.2, 0, 0, 3), (0.8, 2.3, 0, 2.3), (1.2, 0, 2.7, 2.7)],
)
def test_jitter_before_bounds(monkeypatch, factor, minimum, maximum, expected):
    sample = Mock(return_value=factor)
    sleep = AsyncMock()
    monkeypatch.setattr(pacing, "uniform", sample)
    monkeypatch.setattr(pacing, "monotonic", lambda: 0)
    monkeypatch.setattr(pacing, "sleep", sleep)
    timer = Pacing(PacingConfig(enabled=True, min_delay=minimum, max_delay=maximum))
    asyncio.run(timer.wait("首条"))
    timer.mark_sent()
    asyncio.run(timer.wait("字" * 30))
    sample.assert_called_once_with(0.8, 1.2)
    sleep.assert_awaited_once_with(expected)
