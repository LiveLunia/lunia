"""管理进程内的有限历史，生命周期与管理进程一致。"""

from collections import deque
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel


class LogItem(BaseModel):
    runtime_id: str | None = None
    id: int
    timestamp: datetime
    level: str
    channel: str
    logger: str
    message: str
    turn_id: str | None


class TokenUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int


class TurnUsage(BaseModel):
    kind: Literal["reported", "estimated", "subtotal", "unknown"] = "unknown"
    complete: bool = False
    records_complete: bool = False
    reported_tokens: int | None = None
    estimated_total_tokens: int | None = None


class RequestSummary(BaseModel):
    runtime_id: str | None = None
    step: int = 0
    estimate: TokenUsage | None = None
    usage_source: Literal["reported", "estimated", "unknown"] = "unknown"
    usage_complete: bool = False
    turn_usage: TurnUsage = TurnUsage()
    turn_id: str
    request_id: str
    conversation: str | None
    started_at: datetime
    model: str
    provider: str
    status: str
    duration_ms: int
    usage: TokenUsage | None
    finish_reason: str | None
    error: str | None


class RequestDetail(RequestSummary):
    context: str | None
    output: str | None
    truncated: bool


class Observations:
    def __init__(self):
        self.logs: deque[LogItem] = deque(maxlen=200)
        self.requests: deque[RequestDetail] = deque(maxlen=100)
        self.sequence = 0
        self.stream_id = uuid4().hex
        self.runtime_id: str | None = None

    def lifecycle(self, message: str, level: str = "INFO") -> None:
        self.append(
            {
                "type": "log",
                "data": dict(
                    timestamp=datetime.now(UTC),
                    level=level,
                    channel="engineering",
                    logger="lunia.application",
                    message=message,
                    turn_id=None,
                ),
            }
        )

    def _summarize(
        self, turn_id: str, steps: int | None, runtime_id: str | None
    ) -> None:
        items = [
            r
            for r in self.requests
            if r.turn_id == turn_id and r.runtime_id == runtime_id
        ]
        if not items:
            return
        records = steps == len(items) and [i.step for i in items] == list(
            range(len(items))
        )
        actual = [i.usage.total_tokens for i in items if i.usage]
        known = [u.total_tokens for i in items if (u := i.usage or i.estimate)]
        summary = TurnUsage(
            records_complete=records, reported_tokens=sum(actual) if actual else None
        )
        if records and len(actual) == len(items):
            summary.kind = "reported"
            summary.complete = True
        elif records and len(known) == len(items):
            summary.kind = "estimated"
            summary.estimated_total_tokens = sum(known)
        elif actual:
            summary.kind = "subtotal"
        for i in items:
            i.turn_usage = summary

    def append(self, frame: dict) -> None:
        if frame["type"] == "turn_end":
            self._summarize(frame["turn_id"], frame.get("steps"), self.runtime_id)
            return
        data = dict(frame["data"], runtime_id=self.runtime_id)
        if frame["type"] == "log":
            self.sequence += 1
            self.logs.append(LogItem.model_validate(dict(data, id=self.sequence)))
        elif frame["type"] == "trace":
            item = RequestDetail.model_validate(data)
            if any(
                r.request_id == item.request_id and r.runtime_id == item.runtime_id
                for r in self.requests
            ):
                return
            if len(self.requests) == self.requests.maxlen:
                old = self.requests.popleft()
                self._summarize(old.turn_id, None, old.runtime_id)
            item.usage_complete = item.usage is not None
            item.usage_source = (
                "reported"
                if item.usage
                else "estimated"
                if item.estimate
                else "unknown"
            )
            self.requests.append(item)
            self._summarize(item.turn_id, None, self.runtime_id)
