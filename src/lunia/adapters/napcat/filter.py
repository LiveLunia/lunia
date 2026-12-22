from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

type QQId = Annotated[str, Field(pattern=r"^[1-9][0-9]*$")]


class EventFilter(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    groups: list[QQId] | None = None
    private: list[QQId] | None = None

    def allows(self, kind: str, cid: str) -> bool:
        if kind not in ("private", "group"):
            return False
        ids = self.groups if kind == "group" else self.private
        return ids is None or cid in ids
