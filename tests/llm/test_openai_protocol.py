import asyncio
import base64
import json
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, Mock, call

import httpx2
import pytest
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessage

from lunia.llm.models import (
    FilePart,
    ImagePart,
    Message,
    TextPart,
    ToolCall,
    parts_to_text,
    to_text,
)
from lunia.llm.protocols.openai import (
    OpenAICompatibleClient,
    from_openai_message,
    to_openai_messages,
    to_openai_tool_calls,
)
from lunia.resources.models import BytesSource, FileSource, URLSource
from lunia.resources.store import ResourceStore

LOGGER = "lunia.llm.protocols.openai"


@pytest.mark.parametrize("debug", [False, True])
def test_multimodal_request_preserves_payload_and_limits_debug_preview(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    debug: bool,
) -> None:
    monkeypatch.setenv("LUNIA_DEBUG", "1" if debug else "0")
    caplog.set_level("DEBUG", logger=LOGGER)
    path = tmp_path / "local image.png"
    path.write_bytes(b"local image")
    data = bytes(range(96))
    encoded = base64.b64encode(data).decode("ascii")
    url = "https://images.invalid/remote.webp?signature=private-token"
    key = "offline-secret"
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "vision-model",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": " 图片回复\n"},
                    },
                ],
            },
        )

    async def scenario() -> tuple[str, str, str]:
        resources = ResourceStore()
        try:
            remote = resources.register(URLSource(url), mime_type="image/webp")
            local = resources.register(FileSource(path), mime_type="image/png")
            memory = resources.register(BytesSource(data), mime_type="image/jpeg")
            original_read = resources.read

            async def read_image(resource_id: str) -> bytes:
                assert resource_id in (local.id, memory.id), "Unexpected resource read"
                return await original_read(resource_id)

            read = AsyncMock(side_effect=read_image)
            monkeypatch.setattr(resources, "read", read)
            sdk = AsyncOpenAI(
                base_url="https://model.invalid",
                api_key=key,
                http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
            )
            monkeypatch.setattr(
                "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
            )
            client = OpenAICompatibleClient("https://model.invalid", key, resources)
            try:
                response = await client.complete(
                    "vision-model",
                    [
                        Message(
                            "user",
                            (
                                TextPart("第一张"),
                                ImagePart(remote.id),
                                TextPart("然后比较\n"),
                                ImagePart(local.id),
                                ImagePart(memory.id),
                                TextPart("最后总结"),
                            ),
                        )
                    ],
                )
                assert response.message == Message(
                    "assistant", (TextPart(" 图片回复\n"),)
                )
                assert read.await_args_list == [call(local.id), call(memory.id)]
            finally:
                await client.close()
            return remote.id, local.id, memory.id
        finally:
            await resources.close()

    remote_id, local_id, memory_id = asyncio.run(scenario())
    (request,) = requests
    assert request.headers["Authorization"] == f"Bearer {key}"
    local_data_url = "data:image/png;base64,bG9jYWwgaW1hZ2U="
    expected_parts = [
        {"type": "text", "text": "第一张"},
        {"type": "image_url", "image_url": {"url": url}},
        {"type": "text", "text": "然后比较\n"},
        {"type": "image_url", "image_url": {"url": local_data_url}},
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
        },
        {"type": "text", "text": "最后总结"},
    ]
    assert json.loads(request.content)["messages"] == [
        {"role": "user", "content": expected_parts}
    ]

    logs = [record.getMessage() for record in caplog.records if record.name == LOGGER]
    if not debug:
        (summary,) = logs
        assert summary.startswith(
            "LLM 请求 model=vision-model response_model=vision-model"
        )
        assert "图片回复" not in summary
        return

    for resource_id, source, mime_type in (
        (remote_id, "URLSource", "image/webp"),
        (local_id, "FileSource", "image/png"),
        (memory_id, "BytesSource", "image/jpeg"),
    ):
        assert (
            f"LLM 图片 resource_id={resource_id} source={source} "
            f"mime_type={mime_type!r}"
        ) in logs

    (request_log,) = [
        entry for entry in logs if entry.startswith("LLM 请求 model=") and "\n" in entry
    ]
    for index, preview in (
        (1, "[图片 URL 已隐藏]"),
        (3, "[图片 Base64 已隐藏，长度=16]"),
        (4, f"[图片 Base64 已隐藏，长度={len(encoded)}]"),
    ):
        expected_parts[index] = {"type": "image_url", "image_url": {"url": preview}}
    assert json.loads(request_log.split("\n", 1)[1]) == {
        "messages": [{"role": "user", "content": expected_parts}],
    }
    (response_log,) = [entry for entry in logs if entry.startswith("LLM 响应")]
    header, body = response_log.split("\n", 1)
    assert header == "LLM 响应 response_model=vision-model finish_reason=stop"
    assert json.loads(body) == {"role": "assistant", "content": " 图片回复\n"}
    for private_value in (encoded[:64], "bG9jYWwgaW1hZ2U=", "private-token", str(path)):
        assert all(private_value not in entry for entry in logs)
    assert all(
        key not in entry and "authorization" not in entry.lower() for entry in logs
    )


@pytest.mark.parametrize(
    "mime_type",
    [
        None,
        "text/plain",
        "image/",
        "image/ ",
        "image/;name=test",
        "image/*",
        "image/not valid",
    ],
)
def test_local_image_requires_valid_mime_type(mime_type: str | None) -> None:
    async def scenario() -> None:
        resources = ResourceStore()
        try:
            resource = resources.register(BytesSource(b"image"), mime_type=mime_type)
            with pytest.raises(ValueError, match="valid image MIME type"):
                await to_openai_messages(
                    [Message("user", (ImagePart(resource.id),))],
                    resources,
                )
        finally:
            await resources.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("text", "has_tool_calls"),
    [(" 文本\n", False), (None, True), (" 文本\n", True)],
    ids=["text", "tool-only", "mixed"],
)
def test_assistant_message_round_trip(text: str | None, has_tool_calls: bool) -> None:
    payload: dict[str, object] = {"role": "assistant", "content": text}
    calls = ()
    if has_tool_calls:
        payload["tool_calls"] = [
            {
                "id": "call_b",
                "type": "function",
                "function": {
                    "name": "get_time",
                    "arguments": ' { "timezone": "日本" }\n',
                },
            },
            {
                "id": "call_a",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"partial":'},
            },
        ]
        calls = (
            ToolCall("call_b", "get_time", ' { "timezone": "日本" }\n'),
            ToolCall("call_a", "lookup", '{"partial":'),
        )

    message = from_openai_message(ChatCompletionMessage.model_validate(payload))
    assert message == Message(
        "assistant", (TextPart(text),) if text is not None else (), calls
    )
    results = [_tool_result(call.id) for call in reversed(calls)]
    assert asyncio.run(
        to_openai_messages([message, *results], Mock(spec=ResourceStore))
    ) == [
        payload,
        *(
            {"role": "tool", "content": "result", "tool_call_id": result.tool_call_id}
            for result in results
        ),
    ]


@pytest.mark.parametrize(
    "content",
    [None, "", " \t\n"],
    ids=["null-text", "empty-text", "whitespace-text"],
)
def test_response_requires_text_or_tool_calls(content: str | None) -> None:
    message = ChatCompletionMessage(role="assistant", content=content, tool_calls=[])
    with pytest.raises(ValueError, match="没有有效内容"):
        from_openai_message(message)


def test_whitespace_is_ignored_when_response_has_tool_calls() -> None:
    message = ChatCompletionMessage.model_validate(
        {
            "role": "assistant",
            "content": " \t\n",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": "{}"},
                }
            ],
        }
    )
    assert from_openai_message(message) == Message(
        "assistant", tool_calls=(ToolCall("call_1", "lookup", "{}"),)
    )


def test_to_text_rejects_tool_metadata_but_parts_to_text_joins_text() -> None:
    parts = (TextPart(" 前缀"), TextPart("\n后缀 "))
    assert parts_to_text(parts) == " 前缀\n后缀 "
    assert to_text(Message("assistant", parts)) == " 前缀\n后缀 "
    assert parts_to_text(()) == ""
    for message in (
        Message("assistant", parts, (ToolCall("call_1", "lookup", "{}"),)),
        Message("tool", parts, tool_call_id="call_1"),
    ):
        assert parts_to_text(message.content) == " 前缀\n后缀 "
        with pytest.raises(ValueError, match="工具调用"):
            to_text(message)


@pytest.mark.parametrize("part", [ImagePart("image"), FilePart("file")])
def test_text_conversion_rejects_non_text_parts(part: ImagePart | FilePart) -> None:
    with pytest.raises(ValueError, match=type(part).__name__):
        parts_to_text((TextPart("text"), part))
    with pytest.raises(ValueError, match=type(part).__name__):
        to_text(Message("assistant", (part,)))


def _assistant_calls(*ids: str) -> Message:
    return Message(
        "assistant", tool_calls=tuple(ToolCall(id_, "lookup", "{}") for id_ in ids)
    )


def _tool_result(id_: str) -> Message:
    return Message("tool", (TextPart("result"),), tool_call_id=id_)


@pytest.mark.parametrize("id_", [None, 123, "", " \t\n"])
def test_outbound_tool_calls_require_valid_ids(id_: object) -> None:
    with pytest.raises(ValueError, match="ToolCall ID 必须"):
        to_openai_tool_calls((ToolCall(cast(str, id_), "lookup", "{}"),))


@pytest.mark.parametrize(
    ("messages", "error"),
    [
        pytest.param([_tool_result("a")], "待回填调用", id="orphan-result"),
        pytest.param(
            [_assistant_calls("a"), _tool_result("b")], "待回填调用", id="unknown-id"
        ),
        pytest.param(
            [_assistant_calls("a", "b"), _tool_result("a")],
            "缺少工具结果",
            id="missing-result",
        ),
        pytest.param(
            [_assistant_calls("a", "b"), _tool_result("a"), _tool_result("a")],
            "待回填调用",
            id="duplicate-result",
        ),
        pytest.param(
            [_assistant_calls("a", "a")], "ToolCall ID 重复", id="duplicate-call"
        ),
        pytest.param(
            [_assistant_calls("a"), _tool_result(" \t\n")],
            "tool 未携带有效字段",
            id="blank-result-id",
        ),
        pytest.param(
            [
                _assistant_calls("a"),
                Message("user", (TextPart("follow-up"),)),
                _tool_result("a"),
            ],
            "不能插入 user",
            id="inserted-user",
        ),
        pytest.param(
            [
                _assistant_calls("a", "b"),
                _tool_result("a"),
                Message("system", (TextPart("instruction"),)),
                _tool_result("b"),
            ],
            "不能插入 system",
            id="inserted-system",
        ),
        pytest.param(
            [_assistant_calls("a"), _assistant_calls("b"), _tool_result("b")],
            "不能插入 assistant",
            id="inserted-assistant",
        ),
    ],
)
def test_encoder_rejects_invalid_tool_history(
    messages: list[Message], error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        asyncio.run(to_openai_messages(messages, Mock(spec=ResourceStore)))


def test_call_id_can_be_reused_after_batch_has_all_results() -> None:
    messages = [
        _assistant_calls("a"),
        _tool_result("a"),
        _assistant_calls("a"),
        _tool_result("a"),
    ]
    payload = asyncio.run(to_openai_messages(messages, Mock(spec=ResourceStore)))
    assert [message["role"] for message in payload] == [
        "assistant",
        "tool",
        "assistant",
        "tool",
    ]
    assert [
        message["tool_call_id"] for message in payload if message["role"] == "tool"
    ] == ["a", "a"]


@pytest.mark.parametrize(
    "message",
    [
        Message(
            "user",
            (ImagePart("res_offline"),),
            tool_calls=(ToolCall("call_1", "example", "{}"),),
        ),
        Message("user", (ImagePart("res_offline"),), tool_call_id="call_1"),
    ],
    ids=["tool-calls", "tool-call-id"],
)
def test_multimodal_user_message_rejects_tool_metadata(message: Message) -> None:
    resources = Mock(spec=ResourceStore)

    async def scenario() -> None:
        with pytest.raises(ValueError, match="不支持工具调用"):
            await to_openai_messages([message], resources)

    asyncio.run(scenario())
    resources.get.assert_not_called()
    resources.read.assert_not_awaited()


@pytest.mark.parametrize(
    ("part", "error"),
    [
        (ImagePart("res_missing"), KeyError),
        (FilePart("res_missing"), NotImplementedError),
    ],
)
def test_unavailable_content_is_rejected(
    part: ImagePart | FilePart, error: type[Exception]
) -> None:
    async def scenario() -> None:
        resources = ResourceStore()
        try:
            with pytest.raises(error, match="res_missing|file input is not supported"):
                await to_openai_messages([Message("user", (part,))], resources)
        finally:
            await resources.close()

    asyncio.run(scenario())
