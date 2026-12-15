from lunia.llm.models import Message, TextPart

from .models import InjectionRole, PromptInjection, PromptPosition


def resolve_injections(
    injections: tuple[PromptInjection, ...],
) -> tuple[PromptInjection, ...]:
    resolved: list[PromptInjection] = []

    for injection in injections:
        if injection.role not in ("system", "user", "assistant"):
            raise ValueError("Invalid injection role")

        if injection.mode not in ("append", "replace"):
            raise ValueError("Invalid injection mode")

        position = injection.position
        if position != "start" and (type(position) is not int or position < 0):
            raise ValueError("Invalid injection position")

        if injection.key is not None and not isinstance(injection.key, str):
            raise ValueError("Invalid injection key")

        if injection.mode == "append":
            if injection.key == "all":
                raise ValueError("'all' is reserved for replace mode")

            resolved.append(injection)
            continue

        if injection.key is None:
            raise ValueError("Replace mode requires a key")

        matched = [
            index
            for index, item in enumerate(resolved)
            if item.role == injection.role
            and item.position == injection.position
            and (injection.key == "all" or item.key == injection.key)
        ]

        if not matched:
            resolved.append(injection)
            continue

        resolved[matched[0]] = injection

        for index in reversed(matched[1:]):
            del resolved[index]

    return tuple(resolved)


def _resolve_position(
    position: PromptPosition,
    length: int,
) -> int:
    if position == "start":
        return 0

    return max(0, length - position)


def _validate_boundary(
    messages: list[Message],
    index: int,
) -> None:
    if index < len(messages) and messages[index].role == "tool":
        raise ValueError(f"Injection at index {index} splits a tool call block")


def inject_messages(
    messages: list[Message],
    injections: tuple[PromptInjection, ...],
) -> list[Message]:
    resolved = resolve_injections(injections)

    groups: dict[int, dict[InjectionRole, list[str]]] = {}

    for injection in resolved:
        index = _resolve_position(
            injection.position,
            len(messages),
        )

        _validate_boundary(messages, index)

        roles = groups.setdefault(index, {})
        contents = roles.setdefault(injection.role, [])
        contents.append(injection.content)

    result: list[Message] = []

    for index in range(len(messages) + 1):
        for role, contents in groups.get(index, {}).items():
            result.append(
                Message(
                    role=role,
                    content=(TextPart("\n\n".join(contents)),),
                )
            )

        if index < len(messages):
            result.append(messages[index])

    return result
