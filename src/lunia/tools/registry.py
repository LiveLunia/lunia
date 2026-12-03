from copy import deepcopy
from dataclasses import replace

from jsonschema import Draft202012Validator, SchemaError
from referencing.jsonschema import DRAFT202012

from lunia.llm.models import ToolDefinition

from .models import Tool


class ToolRegistry:
    """注册后的工具定义及其 Schema 由内部调用方按只读使用。"""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        name = tool.definition.name
        if not isinstance(name, str) or not name.strip():
            raise ValueError("工具定义必须包含名称")
        if name in self._tools:
            raise ValueError(f"工具已注册: {name!r}")

        schema = deepcopy(tool.definition.parameters)
        if not isinstance(schema, dict):
            raise SchemaError("工具参数 Schema 必须是 JSON 对象")
        Draft202012Validator.check_schema(schema)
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
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"未注册的工具: {name!r}")
        return tool

    def remove(self, name: str) -> None:
        if name not in self._tools:
            raise KeyError(f"未注册的工具: {name!r}")
        del self._tools[name]

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(tool.definition for tool in self._tools.values())
