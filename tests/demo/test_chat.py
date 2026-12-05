import asyncio
from dataclasses import replace
from unittest.mock import Mock, call

import pytest

from lunia.core.actions.models import SendMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    AtSegment,
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    MessageSegment,
    TextSegment,
    UnknownSegment,
)
from lunia.demo.chat import ChatDemo
from lunia.harness import ConvService, HarnessResult, SessionKey
from lunia.llm import LLMResponse, Message
from lunia.llm.models import ContentPart, ImagePart, TextPart
from lunia.resources.models import URLSource
from lunia.resources.store import ResourceStore

PEER = "2"
PRIVATE_MESSAGE = MessageEvent(
    platform="qq",
    account_id="1",
    conversation_type="private",
    conversation_id=PEER,
    conversation_name=None,
    actor_id=PEER,
    actor_name=None,
    actor_alias=None,
    timestamp=123,
    payload=MessagePayload("42", ()),
)
IMAGE_A = ImageSegment(None, "https://images.invalid/first.png")
IMAGE_B = ImageSegment(None, "HTTP://images.invalid/second.jpg")
NO_URL = ImageSegment("local.png", None)


@pytest.fixture
def chat_demo() -> tuple[ChatDemo, Mock, Mock, Mock]:
    harness = Mock(spec=ConvService)
    actions = Mock(spec=ActionRouter)
    resources = Mock(spec=ResourceStore)
    answer = Message("assistant", (TextPart("收到"),))
    harness.chat.return_value = HarnessResult(
        LLMResponse(answer, "offline", finish_reason="stop"), (answer,)
    )
    resources.register.side_effect = [Mock(id="first"), Mock(id="second")]
    demo = ChatDemo(
        harness,
        actions,
        resources,
        chat_model="configured-chat",
        private_allowlist=(PEER, "7"),
        group_trigger="Pigeon",
    )
    return demo, harness, actions, resources


@pytest.mark.parametrize(
    ("event", "segments", "expected", "urls"),
    [
        pytest.param(
            PRIVATE_MESSAGE,
            (TextSegment("  你好  "),),
            (TextPart("  你好  "),),
            (),
            id="text",
        ),
        pytest.param(
            PRIVATE_MESSAGE,
            (IMAGE_A,),
            (ImagePart("first"),),
            (IMAGE_A.url,),
            id="image-only-private",
        ),
        pytest.param(
            replace(PRIVATE_MESSAGE, actor_id="7", conversation_id="7"),
            (TextSegment("你好"),),
            (TextPart("你好"),),
            (),
            id="second-allowlisted-qq",
        ),
        pytest.param(
            replace(PRIVATE_MESSAGE, conversation_type="group", conversation_id="10"),
            (
                TextSegment("请问 PiGeOn"),
                IMAGE_A,
                AtSegment("1"),
                TextSegment("对比一下"),
                NO_URL,
                ImageSegment("local.png", "https://[::1"),
                IMAGE_B,
                TextSegment("这两张图有何区别？"),
            ),
            (
                TextPart("请问 PiGeOn"),
                ImagePart("first"),
                TextPart("对比一下"),
                ImagePart("second"),
                TextPart("这两张图有何区别？"),
            ),
            (IMAGE_A.url, IMAGE_B.url),
            id="mixed-group-segment-order",
        ),
    ],
)
def test_chat_demo_sends_supported_parts_in_order(
    chat_demo: tuple[ChatDemo, Mock, Mock, Mock],
    event: MessageEvent,
    segments: tuple[MessageSegment, ...],
    expected: tuple[ContentPart, ...],
    urls: tuple[str, ...],
) -> None:
    demo, harness, actions, resources = chat_demo
    event = replace(event, payload=MessagePayload("42", segments))

    asyncio.run(demo.handle(EventEnvelope(event, "qq-offline")))

    assert resources.register.call_args_list == [
        call(source=URLSource(url)) for url in urls
    ]
    harness.chat.assert_awaited_once_with(
        SessionKey("qq-offline", event.conversation_type, event.conversation_id),
        Message("user", expected),
        model="configured-chat",
    )
    actions.execute.assert_awaited_once_with(
        SendMessage(
            "qq-offline", event.conversation_type, event.conversation_id, "收到"
        )
    )


@pytest.mark.parametrize(
    "segments",
    [
        pytest.param((TextSegment("  \t\n"),), id="whitespace"),
        pytest.param((AtSegment("1"), UnknownSegment("emoji", {})), id="unsupported"),
        pytest.param((NO_URL,), id="missing-image-url"),
        pytest.param(
            (ImageSegment("local.png", "file:///local.png"),), id="non-http-url"
        ),
        pytest.param((ImageSegment("local.png", "https://"),), id="url-without-host"),
        pytest.param(
            (ImageSegment("local.png", "https://bad host.invalid/test"),),
            id="whitespace-in-host",
        ),
    ],
)
def test_chat_demo_ignores_messages_without_usable_content(
    chat_demo: tuple[ChatDemo, Mock, Mock, Mock], segments: tuple[MessageSegment, ...]
) -> None:
    demo, harness, actions, resources = chat_demo
    event = replace(PRIVATE_MESSAGE, payload=MessagePayload("42", segments))

    asyncio.run(demo.handle(EventEnvelope(event, "qq-offline")))

    resources.register.assert_not_called()
    harness.chat.assert_not_awaited()
    actions.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("event", "segments"),
    [
        pytest.param(
            replace(PRIVATE_MESSAGE, conversation_type="group", conversation_id="10"),
            (TextSegment("Hello Lunia"), IMAGE_A),
            id="group-without-trigger",
        ),
        pytest.param(
            replace(PRIVATE_MESSAGE, conversation_type="group", conversation_id="10"),
            (IMAGE_A,),
            id="image-only-group",
        ),
        pytest.param(
            replace(PRIVATE_MESSAGE, conversation_id="3"),
            (TextSegment("Lunia"), IMAGE_A),
            id="private-outside-allowlist",
        ),
        pytest.param(
            replace(PRIVATE_MESSAGE, actor_id=PRIVATE_MESSAGE.account_id),
            (IMAGE_A,),
            id="self-message",
        ),
    ],
)
def test_chat_demo_filters_before_registering_images(
    chat_demo: tuple[ChatDemo, Mock, Mock, Mock],
    event: MessageEvent,
    segments: tuple[MessageSegment, ...],
) -> None:
    demo, harness, actions, resources = chat_demo
    event = replace(event, payload=MessagePayload("42", segments))

    asyncio.run(demo.handle(EventEnvelope(event, "qq-offline")))

    resources.register.assert_not_called()
    harness.chat.assert_not_awaited()
    actions.execute.assert_not_awaited()
