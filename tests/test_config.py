import asyncio
from pathlib import Path

import pytest
import yaml

from lunia.actor.pacing import PacingConfig
from lunia.config import ConfigError, load_config
from lunia.core.runtime import main
from lunia.harness.models import PromptInjection
from lunia.llm.config import ModelConfig

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.yaml"
TEST_TOKEN = "secret-napcat-token"
TEST_KEY = "secret-deepseek-key"


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("NAPCAT_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("DEEPSEEK_API_KEY", TEST_KEY)
    path = tmp_path / "config.yaml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def test_load_example(config_file: Path) -> None:
    config = load_config(config_file)
    assert config.napcat.adapter_id == "main"
    assert config.napcat.url == "ws://127.0.0.1:13799"
    assert config.napcat.token == TEST_TOKEN
    assert config.providers["deepseek"].api_key == TEST_KEY
    assert config.providers["deepseek"].base_url == "https://api.deepseek.com"
    assert config.models == {"chat": ModelConfig("deepseek", "deepseek-flash")}
    assert config.max_turns == 20
    assert config.actor.id == "default"
    assert config.actor.pacing == PacingConfig(enabled=True)
    assert config.actor.name == "Lunia"
    assert config.actor.system_prompt.startswith("你是Lunia")
    assert config.actor.injections == ()
    for tag in (
        "<speech>",
        "<at>Minai</at>",
        "<reply>m23</reply>",
        "<recall>m24</recall>",
        "<intent>",
        "<poke/>",
        "<poke>",
        "<pokeself/>",
        "<perceive>#1</perceive>",
        "<observation>",
    ):
        assert tag in config.actor.xmlite_prompt
    assert "[原消息已撤回]" in config.actor.perception_prompt
    assert "立即结束本次生成" in config.actor.xmlite_prompt
    assert "不会结束生成" in config.actor.xmlite_prompt
    assert "不要猜测图片内容" in config.actor.xmlite_prompt
    assert config.actor.chat_model == "chat"
    assert config.actor.private_allowlist == ("YOUR_QQ_ID",)
    assert config.actor.group_trigger == "lunia"
    assert TEST_TOKEN not in repr(config)
    assert TEST_KEY not in repr(config)


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, PacingConfig()),
        ({"enabled": False, "first_delay": 3}, PacingConfig(first_delay=3)),
        (
            {"min_delay": 2, "max_delay": 2, "jitter": 1},
            PacingConfig(min_delay=2, max_delay=2, jitter=1),
        ),
        (
            {"min_delay": 1, "jitter": 0, "chars_per_minute": 0.5},
            PacingConfig(min_delay=1, jitter=0, chars_per_minute=0.5),
        ),
    ],
)
def test_pacing_config(config_file, settings, expected):
    data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    del data["actor"]["pacing"]
    if settings:
        data["actor"]["pacing"] = settings
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert load_config(config_file).actor.pacing == expected


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", 1),
        ("first_delay", -1),
        ("base_delay", float("inf")),
        ("chars_per_minute", 0),
        ("chars_per_minute", -1),
        ("chars_per_minute", True),
        ("chars_per_minute", float("inf")),
        ("jitter", -0.1),
        ("jitter", 1.1),
        ("jitter", float("nan")),
        ("min_delay", "1"),
        ("max_delay", 0.5),
    ],
)
def test_invalid_pacing_config(config_file, key, value):
    data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    data["actor"]["pacing"] = {"min_delay": 1, key: value}
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"actor.pacing.{key}"):
        load_config(config_file)


@pytest.mark.parametrize(
    "field", ["max_depth", "max_chars_per_level", "max_total_chars", "max_dereferences"]
)
def test_quote_limits(config_file, field):
    data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert (
        getattr(load_config(config_file).actor.quotes, field)
        == data["actor"]["quotes"][field]
    )
    data["actor"]["quotes"][field] = 0
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"actor.quotes.{field}"):
        load_config(config_file)


def test_xmlite_reminder_uses_configured_protocol(config_file: Path) -> None:
    template = config_file.read_text(encoding="utf-8")
    enabled = template.replace("injections: []", "injections:").replace(
        "\n        # ", "\n        "
    )
    config_file.write_text(enabled, encoding="utf-8")
    actor = load_config(config_file).actor
    (reminder,) = actor.injections
    assert reminder.key == "xmlite_reminder" and reminder.position == 0
    assert "当前可用" in reminder.content and "<" not in reminder.content
    assert actor.xmlite_prompt.count("<perceive>") == 2
    assert "<perceive>m37</perceive>" in actor.xmlite_prompt
    assert actor.xmlite_prompt.count("<observation>") == 1


def test_optional_injections(config_file: Path) -> None:
    template = config_file.read_text(encoding="utf-8")
    config_file.write_text(template.replace("injections: []", ""), encoding="utf-8")
    assert load_config(config_file).actor.injections == ()

    config_file.write_text(
        template.replace(
            "injections: []",
            """injections:
        - content: first
        - content: tail
          key: hint
          position: 0
        - content: next
          key: hint
          position: 0
          mode: replace
        - content: earlier
          role: user
          position: 1""",
        ),
        encoding="utf-8",
    )
    assert load_config(config_file).actor.injections == (
        PromptInjection("first"),
        PromptInjection("tail", key="hint", position=0),
        PromptInjection("next", key="hint", position=0, mode="replace"),
        PromptInjection("earlier", role="user", position=1),
    )


@pytest.mark.parametrize(
    "value",
    [
        "null",
        "{}",
        "[bad]",
        "[{}]",
        "[{content: '  '}]",
        "[{content: ok, enabled: 1}]",
        "[{content: ok, role: tool}]",
        "[{content: ok, position: false}]",
        "[{content: ok, position: -1}]",
        "[{content: ok, mode: replace}]",
        "[{content: ok, key: all}]",
    ],
)
def test_invalid_injections(config_file: Path, value: str) -> None:
    config_file.write_text(
        config_file.read_text(encoding="utf-8").replace(
            "injections: []", f"injections: {value}"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=r"actor\.injections"):
        load_config(config_file)


def test_multiple_providers_and_model_aliases(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTHER_API_KEY", "other-key")
    yaml_text = config_file.read_text(encoding="utf-8")
    yaml_text = yaml_text.replace(
        "\n    models:",
        '        other:\n            base_url: "https://other.invalid/v1"\n'
        '            api_key_env: "OTHER_API_KEY"\n\n    models:',
    ).replace(
        "harness:",
        '        alternate:\n            provider: "other"\n            model_id: "some-model"\n'
        "            generation:\n                temperature: 0\n"
        "                max_tokens: 320\n\nharness:",
    )
    config_file.write_text(
        yaml_text.replace('chat_model: "chat"', 'chat_model: "alternate"').replace(
            '- "YOUR_QQ_ID"', '- "00123"\n            - "456"'
        ),
        encoding="utf-8",
    )

    config = load_config(config_file)
    assert set(config.providers) == {"deepseek", "other"}
    assert config.providers["other"].api_key == "other-key"
    assert config.models["alternate"] == ModelConfig(
        "other", "some-model", temperature=0, max_tokens=320
    )
    assert config.actor.chat_model == "alternate"
    assert config.actor.private_allowlist == ("00123", "456")


@pytest.mark.parametrize(
    ("original", "invalid", "field"),
    [
        ('adapter_id: "main"', "adapter_id: 3", "napcat.adapter_id"),
        ('url: "ws://127.0.0.1:13799"', 'url: "http://localhost"', "napcat.url"),
        ("max_turns: 20", "max_turns: true", "harness.max_turns"),
        ('id: "default"', "id: 1", "actor.id"),
        ("xmlite_prompt: |", "other_prompt: |", "actor.xmlite_prompt"),
        ('- "YOUR_QQ_ID"', "- 12345", r"actor.response.private_allowlist\[0\]"),
        ('group_trigger: "lunia"', 'group_trigger: ""', "actor.response.group_trigger"),
        ('provider: "deepseek"', 'provider: "missing"', "llm.models.chat.provider"),
        ('chat_model: "chat"', 'chat_model: "missing"', "actor.chat_model"),
        ("temperature: null", "temperature: false", "generation.temperature"),
        ("max_tokens: null", "max_tokens: 0", "generation.max_tokens"),
        (
            "reasoning_effort: null",
            "reasoning_effort: 5",
            "generation.reasoning_effort",
        ),
        (
            "reasoning_effort: null",
            "reasoning_effort: [",
            "YAML 格式错误",
        ),
    ],
)
def test_invalid_config(
    config_file: Path, original: str, invalid: str, field: str
) -> None:
    config_file.write_text(
        config_file.read_text(encoding="utf-8").replace(original, invalid),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=field) as error:
        load_config(config_file)
    assert TEST_TOKEN not in str(error.value)
    assert TEST_KEY not in str(error.value)


@pytest.mark.parametrize("env_name", ["NAPCAT_TOKEN", "DEEPSEEK_API_KEY"])
def test_missing_secret(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, env_name: str
) -> None:
    monkeypatch.delenv(env_name)
    with pytest.raises(ConfigError, match=f"缺少环境变量 '{env_name}'"):
        load_config(config_file)


@pytest.mark.parametrize(
    "base_url", ["https://api.deepseek.com", "https://compatible.invalid"]
)
def test_load_generation_options(config_file: Path, base_url: str) -> None:
    config_file.write_text(
        config_file.read_text(encoding="utf-8")
        .replace("https://api.deepseek.com", base_url)
        .replace("temperature: null", "temperature: 0.5")
        .replace("max_tokens: null", "max_tokens: 300")
        .replace("reasoning_effort: null", 'reasoning_effort: "custom-effort"'),
        encoding="utf-8",
    )
    assert load_config(config_file).models["chat"] == ModelConfig(
        "deepseek",
        "deepseek-flash",
        temperature=0.5,
        max_tokens=300,
        reasoning_effort="custom-effort",
    )


def test_main_reports_missing_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path))
    with pytest.raises(
        SystemExit, match=r"找不到 .*config\.yaml.*config\.example\.yaml"
    ):
        asyncio.run(main())


@pytest.mark.parametrize("field", ["max_depth", "max_nodes", "max_chars"])
def test_forward_limits(config_file, field):
    data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    configured = data["actor"].pop("forwards")
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert getattr(load_config(config_file).actor.forwards, field) == configured[field]
    data["actor"]["forwards"] = {field: False}
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"actor.forwards.{field}"):
        load_config(config_file)
