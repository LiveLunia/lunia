from copy import deepcopy
from dataclasses import replace

from jsonschema import Draft202012Validator, SchemaError
from referencing.jsonschema import DRAFT202012

from lunia.llm.models import ToolDefinition

from .models import Tool


class ToolRegistry:
    """工具目录，在注册入口严格校验定义并在内部按只读契约共享。"""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """校验并注册工具；名称非法、重复注册或 Schema 非 Draft 2020-12 时抛错。"""
        name = tool.definition.name
        if not isinstance(name, str) or not name.strip():
            raise ValueError("工具定义必须包含名称")
        if name in self._tools:
            raise ValueError(f"工具已注册: {name!r}")

        # 入口处深拷贝一次，隔离调用方后续对原 dict 的修改；之后对内部可信模块只读共享。
        schema = deepcopy(tool.definition.parameters)
        if not isinstance(schema, dict):
            raise SchemaError("工具参数 Schema 必须是 JSON 对象")
        Draft202012Validator.check_schema(schema)
        # 递归检查所有嵌套子 schema，拒绝在局部混用旧版 JSON Schema 方言。
        draft = Draft202012Validator.META_SCHEMA["$id"]
        pending = [schema]
        while pending:
            subschema = pending.pop()
            if subschema.get("$schema", draft) not in (draft, f"{draft}#"):
                raise SchemaError("工具参数 Schema 仅支持 Draft 2020-12")
            pending.extend(
                child
                for child in DRAFT202012.subresources_of(subschema)
                if isinstance(child, dict)
            )
        definition = replace(tool.definition, parameters=schema)
        self._tools[name] = replace(tool, definition=definition)

    def get(self, name: str) -> Tool:
        """按名称获取已注册工具；未注册时抛出 KeyError。"""
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"未注册的工具: {name!r}")
        return tool

    def remove(self, name: str) -> None:
        """移除已注册工具；未注册时抛出 KeyError。"""
        if name not in self._tools:
            raise KeyError(f"未注册的工具: {name!r}")
        del self._tools[name]

    def definitions(self) -> tuple[ToolDefinition, ...]:
        """返回已注册工具定义的只读视图，供可信调用方选取并传入请求。"""
        return tuple(tool.definition for tool in self._tools.values())
