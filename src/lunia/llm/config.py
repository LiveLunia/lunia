from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    """单个 OpenAI 兼容 Provider 的连接配置；api_key 不参与 repr 输出。"""

    base_url: str
    api_key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ModelConfig:
    """模型别名对应的 Provider、远端 model_id 及模型级默认生成参数。

    默认参数为 None 时请求透传省略；单次请求的显式非 None 值优先覆盖。
    """

    provider: str
    model_id: str
    temperature: float | None = None
    max_tokens: int | None = None
    reasoning_effort: str | None = None
    context_window: int | None = None
