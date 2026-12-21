"""管理进程内的有限历史，随新角色实例重置。"""

from collections import deque
from datetime import datetime

from pydantic import BaseModel


class LogItem(BaseModel):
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


class RequestSummary(BaseModel):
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

    def append(self, frame: dict) -> None:
        if frame["type"] == "log":
            self.sequence += 1
            self.logs.append(LogItem(id=self.sequence, **frame["data"]))
        elif frame["type"] == "trace":
            self.requests.append(RequestDetail.model_validate(frame["data"]))
