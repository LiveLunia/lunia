import logging

import pytest

from lunia.core.logging import setup_logging


@pytest.mark.parametrize(
    ("file_setting", "debug_setting", "file_enabled", "debug_enabled"),
    [
        (None, None, True, False),
        ("1", "1", True, True),
        ("0", "1", False, True),
        ("other", "other", True, False),
    ],
)
def test_log_outputs(
    monkeypatch,
    tmp_path,
    capsys,
    file_setting,
    debug_setting,
    file_enabled,
    debug_enabled,
):
    monkeypatch.chdir(tmp_path)
    for key, value in (
        ("LUNIA_FILE_LOG", file_setting),
        ("LUNIA_DEBUG", debug_setting),
    ):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)

    logger = logging.getLogger("lunia")
    protocol = logging.getLogger("lunia.llm.protocols.openai")
    monkeypatch.setattr(logger, "handlers", [])
    previous_levels = logger.level, protocol.level
    previous_propagate = logger.propagate
    try:
        setup_logging()
        protocol.debug("完整请求与响应")
        protocol.info("模型摘要")
        console = capsys.readouterr().err
        assert "模型摘要" in console
        assert ("完整请求与响应" in console) == debug_enabled
        path = tmp_path / "logs" / "lunia.log"
        assert path.exists() == file_enabled
        if file_enabled:
            contents = path.read_text(encoding="utf-8")
            assert "模型摘要" in contents
            assert ("完整请求与响应" in contents) == debug_enabled
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.setLevel(previous_levels[0])
        protocol.setLevel(previous_levels[1])
        logger.propagate = previous_propagate
