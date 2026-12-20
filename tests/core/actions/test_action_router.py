import asyncio
from unittest.mock import AsyncMock

import pytest

from lunia.core.actions.errors import CapabilityError
from lunia.core.actions.executor import ActionExecutor
from lunia.core.actions.models import Action, Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import TextSegment
from lunia.core.providers import AdapterProviders, MessageProvider


def test_action_router_routes_by_adapter_id() -> None:
    async def scenario() -> None:
        router = ActionRouter()

        main = AsyncMock(spec=MessageProvider)
        test = AsyncMock(spec=MessageProvider)
        test.send_message.return_value = SendMessageResult("42")
        main.send_poke.return_value = None

        router.register("napcat-main", AdapterProviders(message=main))
        router.register("napcat-test", AdapterProviders(message=test))

        send = SendMessage(
            "napcat-test", "group", "123456", (TextSegment("你好"),), account_id="1"
        )
        poke = Poke("napcat-main", "group", "123456", "2", account_id="1")

        assert await router.execute(send) == SendMessageResult("42")
        assert await router.execute(poke) is None
        main.send_message.assert_not_awaited()
        main.send_poke.assert_awaited_once_with(
            account_id="1",
            conversation_type="group",
            conversation_id="123456",
            user_id="2",
        )
        test.send_message.assert_awaited_once_with(
            account_id="1",
            conversation_type="group",
            conversation_id="123456",
            segments=(TextSegment("你好"),),
        )
        test.send_poke.assert_not_awaited()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("action", "capability"),
    [
        (
            SendMessage(
                "target", "private", "2", (TextSegment("你好"),), account_id="1"
            ),
            "消息发送",
        ),
        (Poke("target", "private", "2", "2", account_id="1"), "戳一戳"),
    ],
)
def test_action_router_reports_target_missing_capability(
    action: Action, capability: str
) -> None:
    router = ActionRouter()
    other = AsyncMock(spec=MessageProvider)
    router.register("target", AdapterProviders())
    router.register("other", AdapterProviders(message=other))

    with pytest.raises(CapabilityError, match=f"Adapter target 不支持{capability}"):
        asyncio.run(router.execute(action))

    other.send_message.assert_not_awaited()
    other.send_poke.assert_not_awaited()


def test_action_router_registration_and_unknown_adapter() -> None:
    providers_by_adapter: dict[str, AdapterProviders] = {}
    router = ActionRouter(providers_by_adapter)
    provider = AsyncMock(spec=MessageProvider)
    provider.send_message.return_value = SendMessageResult("42")
    providers = AdapterProviders(message=provider)
    action = SendMessage(
        "target", "private", "2", (TextSegment("你好"),), account_id="1"
    )
    router.register("target", providers)

    with pytest.raises(ValueError, match="Adapter 已注册: target"):
        router.register("target", AdapterProviders())

    assert providers_by_adapter["target"] is providers
    assert asyncio.run(router.execute(action)) == SendMessageResult("42")
    router.unregister("target")
    assert "target" not in providers_by_adapter

    with pytest.raises(LookupError, match="未找到 Adapter: target"):
        asyncio.run(router.execute(action))
    provider.send_message.assert_awaited_once_with(
        account_id="1",
        conversation_type="private",
        conversation_id="2",
        segments=(TextSegment("你好"),),
    )


def test_action_router_forwards_action_and_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = ActionRouter()
    providers = AdapterProviders()
    action = Poke("target", "private", "2", "2", account_id="1")
    execute = AsyncMock(return_value=None)
    monkeypatch.setattr(ActionExecutor, "execute", execute)
    router.register("target", providers)

    assert asyncio.run(router.execute(action)) is None
    execute.assert_awaited_once_with(action, providers)
    received_action, received_providers = execute.await_args_list[0].args
    assert received_action is action
    assert received_providers is providers
