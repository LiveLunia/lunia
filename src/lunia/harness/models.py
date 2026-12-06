from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from lunia.llm.models import LLMResponse, Message, StreamEvent, Usage

# 流式事件异步回调契约：按到达顺序依次 await 调用，仅用于实时观测/呈现，
# 不代表当前 Turn 已提交；回调抛异常或被取消时会中止当前流并触发底层流关闭。
type StreamHandler = Callable[[StreamEvent], Awaitable[None]]

# 注入位置："system" 为系统提示词；int 为深度注入预留（尚未实现）。
type PromptPosition = Literal["system"] | int


@dataclass(frozen=True, slots=True)
class PromptInjection:
    """单次请求的提示词注入条目。

    仅动态组装进当次请求，不写入 Session 历史；目前仅支持 position="system"。
    """

    content: str
    position: PromptPosition = "system"


@dataclass(frozen=True, slots=True)
class HarnessResult:
    """HarnessEngine.run() 正常完成后的单轮执行结果。

    response 为最终 stop 响应；messages 仅包含本轮新产生的消息序列（含工具调用与
    回填结果，不含输入历史和用户输入）；usage 为各步累计用量，任一步缺失时为 None。
    """

    response: LLMResponse
    messages: tuple[Message, ...]
    usage: Usage | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    """会话历史中的最小原子提交与裁剪单位。

    完整打包一次用户输入及其触发的全部模型与工具消息，按整轮裁剪以避免破坏
    assistant(tool_calls) 与对应 tool 结果的协议配对。
    """

    messages: tuple[Message, ...]
