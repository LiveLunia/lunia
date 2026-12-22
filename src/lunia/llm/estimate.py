"""Small per-process heuristics, never a replacement for provider usage."""

import json
from collections import deque
from dataclasses import asdict
from math import ceil
from statistics import median

from .models import ImagePart, Message, TextPart, ToolDefinition


def text_units(size: int) -> int:
    return ceil(size / 3)


class Estimator:
    def __init__(self):
        self.samples: dict[tuple[str, str], deque[float]] = {}

    def observe(self, key: tuple[str, str], raw: int, reported: int) -> None:
        if raw >= 128 and reported > 0:
            self.samples.setdefault(key, deque(maxlen=32)).append(reported / raw)

    def adjust(self, key: tuple[str, str], raw: int) -> int:
        values = self.samples.get(key)
        if not values or len(values) < 8:
            return raw
        return ceil(raw * max(0.8, min(2.0, median(values))))

    @staticmethod
    def raw(count: int, text_bytes: int, images: int, tools: object = None) -> int:
        extra = len(json.dumps(tools, ensure_ascii=False).encode()) if tools else 0
        return 4 + 6 * count + text_units(text_bytes + extra) + 1024 * images

    def input(
        self,
        key: tuple[str, str],
        messages: list[Message],
        tools: tuple[ToolDefinition, ...] = (),
    ) -> int:
        size = images = 0
        for msg in messages:
            for part in msg.content:
                if isinstance(part, TextPart):
                    size += len(part.text.encode())
                elif isinstance(part, ImagePart):
                    images += 1
            for call in msg.tool_calls:
                size += len(json.dumps(asdict(call), ensure_ascii=False).encode())
            if msg.tool_call_id:
                size += len(msg.tool_call_id.encode())
        return self.adjust(
            key, self.raw(len(messages), size, images, [asdict(t) for t in tools])
        )


estimator = Estimator()
