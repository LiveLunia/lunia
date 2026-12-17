import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import yaml
from yaml.error import MarkedYAMLError

from lunia.llm.config import ModelConfig, ProviderConfig


class ConfigError(ValueError):
    """配置加载或校验失败时抛出的启动错误。"""


@dataclass(frozen=True, slots=True)
class NapCatConfig:
    """NapCat 适配器连接配置；token 不参与 repr 输出。"""

    adapter_id: str
    url: str
    token: str = field(repr=False)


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


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """经校验的只读运行时配置。"""

    napcat: NapCatConfig
    providers: dict[str, ProviderConfig]
    models: dict[str, ModelConfig]
    max_turns: int
    actor: ActorConfig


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


def _load_providers(value: object) -> dict[str, ProviderConfig]:
    providers: dict[str, ProviderConfig] = {}
    for key, raw in _mapping(value, "llm.providers").items():
        name = _text(key, "llm.providers 的别名")
        path = f"llm.providers.{name}"
        provider = _mapping(raw, path)
        providers[name] = ProviderConfig(
            base_url=_url(
                provider.get("base_url"), f"{path}.base_url", ("http", "https")
            ),
            api_key=_secret(provider.get("api_key_env"), f"{path}.api_key_env"),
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
        models[alias] = ModelConfig(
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


def load_config(path: Path = Path("config.yaml")) -> RuntimeConfig:
    """读取并校验 YAML 配置文件，返回只读的 RuntimeConfig。

    按 utf-8-sig 读取，不自动加载 .env；校验跨节引用完整性，且错误不回显密钥值。
    """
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

    root = _mapping(raw, "配置根节点")
    napcat = _mapping(root.get("napcat"), "napcat")
    llm = _mapping(root.get("llm"), "llm")
    harness = _mapping(root.get("harness"), "harness")
    actor = _mapping(root.get("actor"), "actor")
    response = _mapping(actor.get("response"), "actor.response")

    providers = _load_providers(llm.get("providers"))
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

    return RuntimeConfig(
        napcat=NapCatConfig(
            adapter_id=_text(napcat.get("adapter_id"), "napcat.adapter_id"),
            url=_url(napcat.get("url"), "napcat.url", ("ws", "wss")),
            token=_secret(napcat.get("token_env"), "napcat.token_env"),
        ),
        providers=providers,
        models=models,
        max_turns=_positive_int(harness.get("max_turns"), "harness.max_turns"),
        actor=ActorConfig(
            id=_text(actor.get("id"), "actor.id"),
            name=_text(actor.get("name"), "actor.name"),
            system_prompt=_text(actor.get("system_prompt"), "actor.system_prompt"),
            xmlite_prompt=_text(actor.get("xmlite_prompt"), "actor.xmlite_prompt"),
            chat_model=chat_model,
            private_allowlist=qq_ids,
            perception_prompt=_text(
                actor["perception_prompt"], "actor.perception_prompt"
            )
            if "perception_prompt" in actor
            else "",
            group_trigger=_text(
                response.get("group_trigger"), "actor.response.group_trigger"
            ),
        ),
    )
