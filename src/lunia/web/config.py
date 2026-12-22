"""只允许编辑显式投影，环境变量引用始终由磁盘配置决定。"""

import io
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from lunia.actor.policy import ActorPolicy
from lunia.actor.settings import ContextSettings
from lunia.adapters.napcat.filter import EventFilter, QQId
from lunia.config import ConfigError, _url, parse_config, pin_actor_id
from lunia.local import (
    PROMPTS,
    atomic,
    entries,
    key_for,
    local_secret,
    prompt,
    revision,
    vault,
)
from lunia.paths import TEMPLATES, Home

from .auth import AuthError


class Fields(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Provider(Fields):
    base_url: str
    enabled: bool = True


class Generation(Fields):
    temperature: float | None = None
    max_tokens: int | None = None
    reasoning_effort: str | None = None


class Model(Fields):
    context_window: int | None = Field(default=None, gt=0)
    provider: str
    model_id: str
    generation: Generation | None = None


class LLM(Fields):
    providers: dict[str, Provider]
    models: dict[str, Model]


class NapCat(Fields):
    account_id: QQId | None = None
    event_filter: EventFilter | None = None
    adapter_id: str
    url: str


class ResponsePolicy(Fields):
    private_allowlist: list[str]
    group_trigger: str


class Actor(Fields):
    context: ContextSettings = Field(default_factory=ContextSettings)
    policy: ActorPolicy = Field(default_factory=ActorPolicy)
    id: str
    name: str
    chat_model: str
    response: ResponsePolicy


class Harness(Fields):
    max_turns: int = 20


class ApplicationSettings(Fields):
    display_timezone: str = "UTC"


class Editable(Fields):
    application: ApplicationSettings = Field(default_factory=ApplicationSettings)
    napcat: NapCat
    llm: LLM
    actor: Actor
    harness: Harness = Field(default_factory=Harness)


class Revision(Fields):
    revision: str


class Update(Revision):
    config: Editable


class SecretChange(Revision):
    provider: str | None
    value: SecretStr | None


class Probe(Revision):
    provider: str


class SecretState(BaseModel):
    configured: bool
    source: Literal["local", "environment", "none"]
    preview: str | None


class Snapshot(Update):
    legacy_filter: bool
    actor_id_locked: bool
    secrets: dict[str, SecretState]
    restart_required: bool


class PromptChange(Revision):
    name: Literal["system", "personality", "perception", "xmlite"]
    content: str


class RestorePrompt(Revision):
    name: Literal["system", "personality", "perception", "xmlite"]
    confirm: bool


class Prompt(BaseModel):
    default_content: str
    content: str
    source: Literal["inline", "file", "inactive"]


class Prompts(Revision):
    prompts: dict[str, Prompt]
    restart_required: bool


def select(model: type[Fields], data: dict) -> dict:
    return {k: data[k] for k in model.model_fields if k in data}


def project(doc: dict) -> Editable:
    llm = doc["llm"]
    actor = select(Actor, doc["actor"])
    actor["response"] = select(ResponsePolicy, actor["response"])
    models = {}
    for name, item in llm["models"].items():
        entry = select(Model, item)
        if "generation" in entry:
            entry["generation"] = select(Generation, entry["generation"])
        models[name] = entry
    return Editable.model_validate(
        dict(
            napcat=select(NapCat, doc["napcat"]),
            actor=actor,
            harness=select(Harness, doc.get("harness", {})),
            application=select(ApplicationSettings, doc.get("application", {})),
            llm=dict(
                providers={k: select(Provider, v) for k, v in llm["providers"].items()},
                models=models,
            ),
        )
    )


def merge(data: dict, changes: dict) -> None:
    for k, v in changes.items():
        if isinstance(v, dict):
            if k not in data:
                data[k] = {}
            merge(data[k], v)
        elif data.get(k) != v:
            if v is None:
                data.pop(k, None)
            elif k != "enabled" or v is False or k in data:
                data[k] = v


def binding(doc: dict, provider: str | None) -> tuple[str, str | None]:
    if provider is None:
        item = doc["napcat"]
        return item["adapter_id"] + "@" + _url(
            item["url"], "napcat.url", ("ws", "wss")
        ), item.get("token_env")
    item = doc["llm"]["providers"][provider]
    return _url(item["base_url"], "base_url", ("http", "https")), item.get(
        "api_key_env"
    )


def resolve(
    root: Path, doc: dict, provider: str | None
) -> tuple[str | None, SecretState]:
    target, env = binding(doc, provider)
    local = local_secret(root, provider, target)
    value = local or (os.getenv(env) if env else None)
    preview = value[:3] + "…" + value[-4:] if value and len(value) >= 16 else None
    return value, SecretState(
        configured=bool(value),
        source="local" if local else "environment" if env else "none",
        preview=preview,
    )


_lock = RLock()


@contextmanager
def editing():
    with _lock:
        try:
            yield
        except (
            ConfigError,
            ValidationError,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            YAMLError,
            yaml.YAMLError,
        ) as exc:
            message = "请检查 YAML、模型引用和提示词"
            if isinstance(exc, ConfigError):
                if str(exc).startswith("timezone "):
                    raise AuthError(
                        422, "invalid_timezone", "请使用有效的 IANA 时区名称"
                    ) from None
                if str(exc).startswith("actor.policy.ignore_patterns"):
                    raise AuthError(
                        422, "invalid_pattern", "角色过滤正则表达式无效"
                    ) from None
                message = str(exc).split(" ")[0] + " 配置无效"
            raise AuthError(422, "invalid_config", message) from None
        except OSError, subprocess.SubprocessError:
            raise AuthError(500, "storage_error", "本地文件读写失败") from None


class Settings:
    def __init__(self, root: Path):
        self.root = root
        self.path = Home(root).config

    def revision(self) -> str:
        return revision(self.root)

    def check(self, revision: str) -> None:
        if self.revision() != revision:
            raise AuthError(409, "revision_conflict", "文件已变更，请重新读取")

    def load(self) -> dict:
        source = self.path if self.path.exists() else TEMPLATES / "default.yaml"
        text = source.read_text(encoding="utf-8-sig")
        if any(
            isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken))
            for t in yaml.scan(text)
        ):
            raise AuthError(422, "yaml_alias", "含锚点的配置请在本机编辑")
        reader = YAML()
        reader.preserve_quotes = True
        doc = reader.load(text)
        if doc != yaml.safe_load(text):
            raise ValueError
        marker = Home(self.root).actor_id
        if marker.exists():
            fixed = marker.read_text(encoding="utf8")
            if self.path.exists() and doc["actor"]["id"] != fixed:
                raise AuthError(
                    409, "actor_id_locked", "请在 config.yaml 恢复原有角色 ID"
                )
            doc["actor"]["id"] = fixed
        return doc

    def snapshot(self, running: bool) -> Snapshot:
        rev = self.revision()
        doc = self.load()
        config = project(doc)
        secrets = {
            key_for(k): resolve(self.root, doc, k)[1]
            for k in [None, *config.llm.providers]
        }
        self.check(rev)
        return Snapshot(
            legacy_filter=config.napcat.event_filter is None,
            actor_id_locked=self.path.exists() or Home(self.root).actor_id.exists(),
            revision=rev,
            config=config,
            secrets=secrets,
            restart_required=running,
        )

    def save(self, revision: str, doc: dict, validate: bool = False) -> None:
        stream = io.StringIO()
        writer = YAML()
        writer.indent(mapping=4, sequence=4, offset=2)
        writer.dump(doc, stream)
        text = stream.getvalue()
        raw = yaml.safe_load(text)
        if raw != doc:
            raise ValueError
        parse_config(raw, self.root, validate_only=True)
        self.check(revision)
        if not validate:
            home = Home(self.root)
            created = pin_actor_id(home, raw["actor"]["id"])
            try:
                atomic(self.path, text)
            except BaseException:
                if created:
                    home.actor_id.unlink(missing_ok=True)
                raise

    def update(self, body: Update, validate: bool = False) -> None:
        self.check(body.revision)
        doc = self.load()
        if (
            self.path.exists() or Home(self.root).actor_id.exists()
        ) and body.config.actor.id != doc["actor"]["id"]:
            raise AuthError(409, "actor_id_locked", "角色 ID 已固定，只可修改显示名称")
        changes = body.config.model_dump()
        for section in ("application", "harness"):
            if section not in body.config.model_fields_set:
                changes.pop(section)
        if "context" not in body.config.actor.model_fields_set:
            changes["actor"].pop("context")
        for alias, model in body.config.llm.models.items():
            if "context_window" not in model.model_fields_set:
                changes["llm"]["models"][alias].pop("context_window")
        for key in ("event_filter", "account_id"):
            if key not in body.config.napcat.model_fields_set:
                changes["napcat"].pop(key)
        if "policy" not in body.config.actor.model_fields_set:
            changes["actor"].pop("policy")
        elif "policy" in doc["actor"]:
            for key in ("groups", "private"):
                for cid in list(doc["actor"]["policy"].get(key, {})):
                    if cid not in changes["actor"]["policy"][key]:
                        del doc["actor"]["policy"][key][cid]
        if any(
            doc["napcat"].get(k) != changes["napcat"][k] for k in ("adapter_id", "url")
        ):
            doc["napcat"].pop("token_env", None)
        for group in ("providers", "models"):
            old = doc["llm"][group]
            new = changes["llm"][group]
            for name in list(old):
                if name not in new:
                    del old[name]
                elif (
                    group == "providers"
                    and old[name]["base_url"] != new[name]["base_url"]
                ):
                    old[name].pop("api_key_env", None)
        merge(doc, changes)
        self.save(body.revision, doc, validate)

    def secret(self, body: SecretChange) -> None:
        self.check(body.revision)
        target, _ = binding(self.load(), body.provider)
        values = entries(self.root)
        key = key_for(body.provider)
        if body.value is None:
            values.pop(key, None)
        else:
            value = body.value.get_secret_value()
            if (
                not value
                or len(value) > 8192
                or any(not 33 <= ord(c) <= 126 for c in value)
            ):
                raise ValueError
            values[key] = {"target": target, "value": value}
        self.check(body.revision)
        atomic(vault(self.root), json.dumps(values), private=True)

    def prompts(self, running: bool) -> Prompts:
        revision = self.revision()
        actor = self.load()["actor"]
        items = {}
        for name in PROMPTS:
            source = (
                "inline"
                if name + "_prompt" in actor
                else "inactive"
                if name in ("personality", "perception") and "system_prompt" in actor
                else "file"
            )
            items[name] = Prompt(
                source=source,
                content=prompt(self.root, actor, name),
                default_content=(TEMPLATES / f"{name}.md").read_text(encoding="utf8"),
            )
        self.check(revision)
        return Prompts(revision=revision, prompts=items, restart_required=running)

    def restore_prompt(self, body: RestorePrompt) -> None:
        if not body.confirm:
            raise AuthError(422, "confirmation_required", "请确认恢复官方模板")
        self.check(body.revision)
        slot = self.prompts(False).prompts[body.name]
        if slot.source == "inactive":
            raise AuthError(409, "inline_system", "请先迁移内联系统提示词")
        self.write_prompt(
            PromptChange(
                name=body.name, revision=body.revision, content=slot.default_content
            )
        )

    def write_prompt(self, body: PromptChange) -> None:
        self.check(body.revision)
        doc = self.load()
        actor = doc["actor"]
        key = body.name + "_prompt"
        if (
            body.name in ("system", "xmlite") or body.content
        ) and not body.content.strip():
            raise ValueError
        if key in actor or (body.name == "perception" and "system_prompt" in actor):
            actor[key] = body.content
            self.save(body.revision, doc)
        else:
            if body.name in ("personality", "perception") and "system_prompt" in actor:
                raise AuthError(409, "inline_system", "请先迁移内联系统提示词")
            self.check(body.revision)
            atomic(Home(self.root).prompts / (body.name + ".md"), body.content)
