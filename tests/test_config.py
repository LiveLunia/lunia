import asyncio
from pathlib import Path

import pytest

from lunia.config import ConfigError, load_config
from lunia.core.runtime import main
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
    assert config.actor.id == "columbula"
    assert config.actor.name == "小鸽子"
    assert config.actor.system_prompt.startswith("你是小鸽子")
    for tag in ("<speech>", "<intent>", "<poke/>", "<poke>", "<pokeself/>"):
        assert tag in config.actor.xmlite_prompt
    assert config.actor.chat_model == "chat"
    assert config.actor.private_allowlist == ("YOUR_QQ_ID",)
    assert config.actor.group_trigger == "lunia"
    assert TEST_TOKEN not in repr(config)
    assert TEST_KEY not in repr(config)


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
        ('id: "columbula"', "id: 1", "actor.id"),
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
    with pytest.raises(SystemExit, match=r"找不到 config\.yaml.*config\.example\.yaml"):
        asyncio.run(main())
