from unittest.mock import AsyncMock

import pytest
from jsonschema import SchemaError

from lunia.llm.models import ToolDefinition
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry


def test_registry_registers_lists_and_removes_tools() -> None:
    registry = ToolRegistry()
    first = Tool(ToolDefinition("first", "First tool", {}), AsyncMock())
    second = Tool(ToolDefinition("second", "Second tool", {}), AsyncMock())

    registry.register(first)
    registry.register(second)
    assert registry.get("first") == first
    assert registry.get("first").handler is first.handler
    assert registry.definitions() == (first.definition, second.definition)

    registry.remove("first")
    assert registry.definitions() == (second.definition,)
    with pytest.raises(KeyError, match="first"):
        registry.get("first")
    with pytest.raises(KeyError, match="first"):
        registry.remove("first")


@pytest.mark.parametrize("name", ["", " \t\n"])
def test_registry_rejects_blank_names(name: str) -> None:
    registry = ToolRegistry()
    with pytest.raises(ValueError, match="名称"):
        registry.register(Tool(ToolDefinition(name, "", {}), AsyncMock()))
    assert registry.definitions() == ()


def test_registry_rejects_duplicate_without_replacing_tool() -> None:
    registry = ToolRegistry()
    original = Tool(ToolDefinition("lookup", "Original", {}), AsyncMock())
    registry.register(original)

    with pytest.raises(ValueError, match="已注册"):
        registry.register(Tool(ToolDefinition("lookup", "Duplicate", {}), AsyncMock()))

    assert registry.get("lookup").handler is original.handler
    assert registry.definitions() == (original.definition,)


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "invalid"},
        {"properties": {"nested": {"required": "value"}}},
        {"items": [{"type": "integer"}]},
        {"$schema": []},
        {"$schema": "https://schemas.invalid/unknown"},
        {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object"},
        {
            "properties": {
                "value": {"$schema": "http://json-schema.org/draft-07/schema#"}
            }
        },
    ],
    ids=[
        "invalid-type",
        "invalid-nested-schema",
        "legacy-items",
        "invalid-dialect",
        "unknown-dialect",
        "legacy-dialect",
        "nested-legacy-dialect",
    ],
)
def test_registry_rejects_invalid_schema(schema: dict[str, object]) -> None:
    registry = ToolRegistry()
    with pytest.raises(SchemaError):
        registry.register(Tool(ToolDefinition("lookup", "", schema), AsyncMock()))
    assert registry.definitions() == ()


def test_registry_accepts_explicit_draft_2020_12() -> None:
    registry = ToolRegistry()
    definition = ToolDefinition(
        "lookup",
        "",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "properties": {
                "value": {"type": "array", "prefixItems": [{"type": "integer"}]}
            },
        },
    )
    registry.register(Tool(definition, AsyncMock()))
    assert registry.definitions() == (definition,)


def test_registry_copies_input_schema_and_shares_registered_definition() -> None:
    registry = ToolRegistry()
    required = ["value"]
    schema: dict[str, object] = {"type": "object", "required": required}
    registry.register(Tool(ToolDefinition("lookup", "", schema), AsyncMock()))

    required.clear()
    schema["type"] = "string"
    registered = registry.get("lookup")

    assert registered.definition.parameters == {"type": "object", "required": ["value"]}
    assert registry.get("lookup") is registered
    assert registry.definitions()[0] is registered.definition
