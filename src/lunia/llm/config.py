from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    base_url: str
    api_key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ModelConfig:
    provider: str
    model_id: str
    temperature: float | None = None
    max_tokens: int | None = None
    reasoning_effort: str | None = None
