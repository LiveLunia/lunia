from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from lunia.llm.models import ToolDefinition

# 工具执行函数契约：接收已通过 JSON Schema 校验的参数字典，返回回填给模型的文本结果。
type ToolHandler = Callable[
    [dict[str, object]],
    Awaitable[str],
]


@dataclass(frozen=True, slots=True)
class Tool:
    """将工具声明与其异步执行函数绑定为只读注册单元。"""

    definition: ToolDefinition
    handler: ToolHandler
