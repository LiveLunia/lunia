from pydantic import BaseModel, ConfigDict, PositiveInt


class ContextSettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    token_budget: PositiveInt = 16384
    trim_turns: PositiveInt = 2
    time_gap_minutes: PositiveInt = 30
    timezone: str = "UTC"
