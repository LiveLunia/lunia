import ntpath
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import TypeAdapter, ValidationError
from yaml.error import MarkedYAMLError

from lunia.actor.forwards import DEFAULT_FORWARDS, ForwardConfig
from lunia.actor.pacing import DEFAULT_PACING, PacingConfig
from lunia.actor.policy import ActorPolicy
from lunia.actor.quotes import DEFAULT_QUOTES, QuoteConfig
from lunia.actor.settings import ContextSettings
from lunia.adapters.napcat.filter import EventFilter, QQId
from lunia.harness.injection import resolve_injections
from lunia.harness.models import PromptInjection
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.local import local_secret, prompt
from lunia.paths import Home


class ConfigError(ValueError):
    """配置加载或校验失败时抛出的启动错误。"""


def pin_actor_id(home: Home, actor_id: str) -> bool:
    """首次保存或启动旧配置时固定单角色工作空间的身份。"""
    home.data.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with home.actor_id.open("x", encoding="utf8") as file:
            file.write(actor_id)
        return True
    except FileExistsError:
        if home.actor_id.read_text(encoding="utf8") != actor_id:
            raise ConfigError("actor.id 已固定，请恢复原有 ID") from None
        return False


def history_path(actor_id: str, home: Home) -> Path:
    if (
        not isinstance(actor_id, str)
        or not actor_id.strip()
        or len(actor_id) > 255
        or actor_id in (".", "..")
        or ":" in actor_id
        or "/" in actor_id
        or "\\" in actor_id
        or ntpath.isreserved(actor_id)
    ):
        raise ConfigError("actor.id 必须是合法的单级目录名")

    if home.actor_id.exists() and home.actor_id.read_text(encoding="utf8") != actor_id:
        raise ConfigError("actor.id 已固定，请恢复原有 ID")
    root = home.actors.resolve()
    path = root / actor_id / "history.db"
    if path.resolve() != path:
        raise ConfigError("actor.id 对应的历史路径不能重定向到其他位置")
    return path


@dataclass(frozen=True, slots=True)
class NapCatConfig:
    """NapCat 适配器连接配置；token 不参与 repr 输出。"""

    adapter_id: str
    url: str
    token: str = field(repr=False)
    account_id: str | None = None
    event_filter: EventFilter | None = None


@dataclass(frozen=True, slots=True)
class ActorConfig:
    """最小 Actor 运行配置。"""

    id: str
    name: str
    system_prompt: str
    xmlite_prompt: str
    chat_model: str
    private_allowlist: tuple[str, ...]
    group_trigger: str
    perception_prompt: str = ""
    injections: tuple[PromptInjection, ...] = ()
    pacing: PacingConfig = DEFAULT_PACING
    quotes: QuoteConfig = DEFAULT_QUOTES
    forwards: ForwardConfig = DEFAULT_FORWARDS
    policy: ActorPolicy = field(default_factory=ActorPolicy)
    context: ContextSettings = field(default_factory=ContextSettings)


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """经校验的只读运行时配置。"""

    napcat: NapCatConfig
    providers: dict[str, ProviderConfig]
    models: dict[str, ModelConfig]
    max_turns: int
    actor: ActorConfig
    display_timezone: str = "UTC"


def _mapping(value: object, path: str) -> Mapping[object, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{path} 必须是 YAML 映射")
    return cast(Mapping[object, object], value)


def _text(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{path} 必须是非空字符串")
    return value


def _positive_int(value: object, path: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ConfigError(f"{path} 必须是正整数")
    return value


def _load_forwards(value: object) -> ForwardConfig:
    data = _mapping(value, "actor.forwards")

    def limit(key: str, default: int) -> int:
        return _positive_int(data.get(key, default), f"actor.forwards.{key}")

    return ForwardConfig(
        max_depth=limit("max_depth", DEFAULT_FORWARDS.max_depth),
        max_nodes=limit("max_nodes", DEFAULT_FORWARDS.max_nodes),
        max_chars=limit("max_chars", DEFAULT_FORWARDS.max_chars),
    )


def _load_quotes(value: object) -> QuoteConfig:
    data = _mapping(value, "actor.quotes")

    def limit(key: str, default: int) -> int:
        return _positive_int(data.get(key, default), f"actor.quotes.{key}")

    return QuoteConfig(
        max_depth=limit("max_depth", DEFAULT_QUOTES.max_depth),
        max_chars_per_level=limit(
            "max_chars_per_level", DEFAULT_QUOTES.max_chars_per_level
        ),
        max_total_chars=limit("max_total_chars", DEFAULT_QUOTES.max_total_chars),
        max_dereferences=limit("max_dereferences", DEFAULT_QUOTES.max_dereferences),
    )


def _load_pacing(value: object) -> PacingConfig:
    data = _mapping(value, "actor.pacing")
    defaults = DEFAULT_PACING
    enabled = data.get("enabled", defaults.enabled)
    if not isinstance(enabled, bool):
        raise ConfigError("actor.pacing.enabled 必须是布尔值")

    def number(key: str, default: float) -> float:
        raw = data.get(key, default)
        if (
            isinstance(raw, bool)
            or not isinstance(raw, int | float)
            or not 0 <= raw <= sys.float_info.max
        ):
            raise ConfigError(f"actor.pacing.{key} 必须是非负有限数值")
        return float(raw)

    config = PacingConfig(
        enabled=enabled,
        first_delay=number("first_delay", defaults.first_delay),
        base_delay=number("base_delay", defaults.base_delay),
        chars_per_minute=number("chars_per_minute", defaults.chars_per_minute),
        jitter=number("jitter", defaults.jitter),
        min_delay=number("min_delay", defaults.min_delay),
        max_delay=number("max_delay", defaults.max_delay),
    )
    if config.chars_per_minute == 0:
        raise ConfigError("actor.pacing.chars_per_minute 必须是正数")
    if config.jitter > 1:
        raise ConfigError("actor.pacing.jitter 必须在 0 至 1 之间")
    if 0 < config.max_delay < config.min_delay:
        raise ConfigError("actor.pacing.max_delay 非零时不得小于 min_delay")
    return config


def _url(value: object, path: str, schemes: tuple[str, ...]) -> str:
    url = _text(value, path)
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ConfigError(f"{path} 必须是有效的连接地址") from None
    if (
        parsed.scheme not in schemes
        or not parsed.hostname
        or parsed.username is not None
        or port == 0
        or parsed.query
        or parsed.fragment
        or "\\" in url
        or any(ord(c) < 32 for c in url)
        or any(char.isspace() for char in url)
    ):
        raise ConfigError(f"{path} 必须是有效的 {'/'.join(schemes)} 地址")
    return url


def _secret(value: object, path: str) -> str:
    # 配置仅声明环境变量名，不从 YAML 读取明文密钥。
    env_name = _text(value, path)
    if "=" in env_name or "\x00" in env_name:
        raise ConfigError(f"{path} 必须是有效的环境变量名")
    secret = os.getenv(env_name)
    if secret is None or not secret.strip():
        raise ConfigError(f"{path} 缺少环境变量 {env_name!r}")
    if any(not 33 <= ord(char) <= 126 for char in secret):
        raise ConfigError(f"{path} 对应的环境变量必须是无空白的可打印 ASCII")
    return secret


def _load_providers(
    value: object, root: Path, validate_only: bool
) -> dict[str, ProviderConfig]:
    providers: dict[str, ProviderConfig] = {}
    for key, raw in _mapping(value, "llm.providers").items():
        name = _text(key, "llm.providers 的别名")
        path = f"llm.providers.{name}"
        provider = _mapping(raw, path)
        enabled = provider.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ConfigError(f"{path}.enabled 必须是布尔值")
        target = _url(provider.get("base_url"), f"{path}.base_url", ("http", "https"))
        if not enabled:
            continue
        providers[name] = ProviderConfig(
            base_url=target,
            api_key="validation"
            if validate_only
            else local_secret(root, name, target)
            or _secret(provider.get("api_key_env"), f"{path}.api_key_env"),
        )
    return providers


def _load_models(
    value: object, providers: dict[str, ProviderConfig]
) -> dict[str, ModelConfig]:
    models: dict[str, ModelConfig] = {}
    for key, raw in _mapping(value, "llm.models").items():
        alias = _text(key, "llm.models 的别名")
        path = f"llm.models.{alias}"
        model = _mapping(raw, path)
        provider = _text(model.get("provider"), f"{path}.provider")
        if provider not in providers:
            raise ConfigError(f"{path}.provider 引用了未定义的 Provider {provider!r}")
        model_id = _text(model.get("model_id"), f"{path}.model_id")

        generation_path = f"{path}.generation"
        options = _mapping(model.get("generation", {}), generation_path)
        if options.keys() - {"temperature", "max_tokens", "reasoning_effort"}:
            raise ConfigError(f"{generation_path} 包含未知的生成参数")
        temperature = options.get("temperature")
        if temperature is not None and (
            not isinstance(temperature, (float, int))
            or isinstance(temperature, bool)
            or not 0 <= temperature <= 2
        ):
            raise ConfigError(
                f"{generation_path}.temperature 必须是 0 到 2 的数字或 null"
            )
        max_tokens = options.get("max_tokens")
        effort = options.get("reasoning_effort")
        window = model.get("context_window")
        models[alias] = ModelConfig(
            context_window=_positive_int(window, f"{path}.context_window")
            if window is not None
            else None,
            provider=provider,
            model_id=model_id,
            temperature=temperature,
            max_tokens=_positive_int(max_tokens, f"{generation_path}.max_tokens")
            if max_tokens is not None
            else None,
            reasoning_effort=_text(effort, f"{generation_path}.reasoning_effort")
            if effort is not None
            else None,
        )
    return models


def _load_injections(value: object) -> tuple[PromptInjection, ...]:
    if not isinstance(value, list):
        raise ConfigError("actor.injections 必须是列表")
    injections = []
    for index, raw in enumerate(value):
        path = f"actor.injections[{index}]"
        item = dict(_mapping(raw, path))
        enabled = item.pop("enabled", True)
        if not isinstance(enabled, bool):
            raise ConfigError(f"{path}.enabled 必须是布尔值")
        if item.keys() - {"content", "key", "role", "position", "mode"}:
            raise ConfigError(f"{path} 包含未知的注入参数")
        _text(item.get("content"), f"{path}.content")
        injection = PromptInjection(**cast(Mapping[str, Any], item))
        # 这里只做单项校验，替换规则需等 Actor 合并基础提示词后再执行。
        try:
            resolve_injections((injection,))
        except ValueError as exc:
            raise ConfigError(f"{path}: {exc}") from None
        if enabled:
            injections.append(injection)
    return tuple(injections)


def load_config(path: Path | None = None) -> RuntimeConfig:
    """读取并校验 YAML 配置文件，返回只读的 RuntimeConfig。

    按 utf-8-sig 读取，不自动加载 .env；校验跨节引用完整性，且错误不回显密钥值。
    """
    if path is None:
        path = Home.resolve().config
    try:
        raw: object = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ConfigError(
            f"找不到 {path}，请参考 config.example.yaml 创建配置"
        ) from None
    except OSError, UnicodeError:
        raise ConfigError(f"无法以 UTF-8 读取配置文件 {path}") from None
    except MarkedYAMLError as exc:
        mark = exc.problem_mark
        location = f"（第 {mark.line + 1} 行，第 {mark.column + 1} 列）" if mark else ""
        raise ConfigError(f"配置文件 {path} 的 YAML 格式错误{location}") from None
    except yaml.YAMLError:
        raise ConfigError(f"配置文件 {path} 的 YAML 格式错误") from None

    return parse_config(raw, path.parent)


def parse_config(
    raw: object, directory: Path, *, validate_only: bool = False
) -> RuntimeConfig:
    root = _mapping(raw, "配置根节点")
    napcat = _mapping(root.get("napcat"), "napcat")
    llm = _mapping(root.get("llm"), "llm")
    harness = _mapping(root.get("harness", {}), "harness")
    application = _mapping(root.get("application", {}), "application")
    actor = _mapping(root.get("actor"), "actor")
    response = _mapping(actor.get("response"), "actor.response")

    providers = _load_providers(llm.get("providers"), directory, validate_only)
    target = _url(napcat.get("url"), "napcat.url", ("ws", "wss"))
    adapter_id = _text(napcat.get("adapter_id"), "napcat.adapter_id")

    def read(name: str) -> str:
        value = prompt(directory, dict(actor), name)
        if (
            name in ("perception", "personality")
            and not value
            and name + "_prompt" not in actor
        ):
            return ""
        return _text(value, "actor." + name + "_prompt")

    system = read("system")
    personality = read("personality")
    if personality:
        system += "\n\n" + personality
    models = _load_models(llm.get("models"), providers)
    chat_model = _text(actor.get("chat_model"), "actor.chat_model")
    if chat_model not in models:
        raise ConfigError(f"actor.chat_model 引用了未定义的模型 {chat_model!r}")

    allowlist_path = "actor.response.private_allowlist"
    allowlist = response.get("private_allowlist")
    if not isinstance(allowlist, list):
        raise ConfigError(f"{allowlist_path} 必须是 QQ 号字符串列表")
    qq_ids = tuple(
        _text(qq, f"{allowlist_path}[{index}]") for index, qq in enumerate(allowlist)
    )

    actor_id = _text(actor.get("id"), "actor.id")
    history_path(actor_id, Home(directory))
    try:
        context = ContextSettings.model_validate(actor.get("context", {}))
    except ValidationError as exc:
        raise ConfigError(
            "actor.context 配置无效，预算、裁剪轮数和间隔须为正整数"
        ) from exc
    display = application.get("display_timezone", "UTC")
    for zone in (context.timezone, display):
        try:
            if not isinstance(zone, str):
                raise ValueError
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError, OSError) as exc:
            raise ConfigError("timezone 无效，请使用 IANA 时区名称") from exc
    try:
        account = TypeAdapter(QQId | None).validate_python(
            napcat.get("account_id"), strict=True
        )
        filters = TypeAdapter(EventFilter | None).validate_python(
            napcat.get("event_filter")
        )
        policy = ActorPolicy.model_validate(actor.get("policy", {}))
        _ = policy.patterns
    except ValidationError as exc:
        raise ConfigError(
            "napcat.account_id/event_filter/actor.policy 配置无效"
        ) from exc
    except (re.error, OverflowError, RecursionError) as exc:
        raise ConfigError("actor.policy.ignore_patterns 正则表达式无效") from exc
    return RuntimeConfig(
        display_timezone=str(display),
        napcat=NapCatConfig(
            account_id=account,
            event_filter=filters,
            adapter_id=adapter_id,
            url=target,
            token="validation"
            if validate_only
            else local_secret(directory, None, adapter_id + "@" + target)
            or _secret(napcat.get("token_env"), "napcat.token_env"),
        ),
        providers=providers,
        models=models,
        max_turns=_positive_int(harness.get("max_turns", 20), "harness.max_turns"),
        actor=ActorConfig(
            context=context,
            policy=policy,
            id=actor_id,
            name=_text(actor.get("name"), "actor.name"),
            system_prompt=system,
            xmlite_prompt=read("xmlite"),
            injections=_load_injections(actor.get("injections", [])),
            quotes=_load_quotes(actor.get("quotes", {})),
            forwards=_load_forwards(actor.get("forwards", {})),
            pacing=_load_pacing(actor.get("pacing", {})),
            chat_model=chat_model,
            private_allowlist=qq_ids,
            perception_prompt=read("perception"),
            group_trigger=_text(
                response.get("group_trigger"), "actor.response.group_trigger"
            ),
        ),
    )
