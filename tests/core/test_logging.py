import logging
from pathlib import Path

import pytest

from lunia.logging import (
    PERCEPTION_LOGGER_NAME,
    get_logger,
    get_opt_in_debug_logger,
    setup_logging,
)


@pytest.mark.parametrize("console_mode", [None, "mixed", "perception", "other"])
@pytest.mark.parametrize(
    ("file_setting", "debug_setting", "file_enabled", "debug_enabled"),
    [
        (None, None, True, False),
        ("1", "1", True, True),
        ("0", "1", False, True),
        ("0", None, False, False),
        ("other", "other", True, False),
    ],
)
def test_log_outputs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    file_setting: str | None,
    debug_setting: str | None,
    file_enabled: bool,
    debug_enabled: bool,
    console_mode: str | None,
) -> None:
    monkeypatch.chdir(tmp_path)
    for key, value in (
        ("LUNIA_FILE_LOG", file_setting),
        ("LUNIA_DEBUG", debug_setting),
        ("LUNIA_CONSOLE", console_mode),
    ):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)

    logger = logging.getLogger("lunia")
    ordinary = get_logger("lunia.test_logging.ordinary")
    opt_in = get_opt_in_debug_logger("lunia.test_logging.opt_in")
    perception = get_logger(PERCEPTION_LOGGER_NAME)
    external = logging.getLogger("external.test_logging")
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(logger, "handlers", [])
    previous_level = logger.level
    previous_propagate = logger.propagate
    try:
        setup_logging()
        handlers = logger.handlers.copy()
        setup_logging()
        assert logger.handlers == handlers
        assert ordinary.level == opt_in.logger.level == logging.NOTSET
        assert (
            ordinary.getEffectiveLevel() == opt_in.getEffectiveLevel() == logger.level
        )

        ordinary.debug("普通调试信息")
        opt_in.debug("完整请求与响应")
        opt_in.info("模型摘要")
        ordinary.warning("队列已满")
        try:
            raise ValueError("离线错误")
        except ValueError:
            ordinary.exception("执行失败")
        ordinary.critical("严重故障")
        body = "[QQ][私聊] Alice: 正文\n第二行"
        perception.info("%s", body)
        external.debug("第三方调试信息")
        output = capsys.readouterr()
        console = output.err
        engineering_console = console_mode != "perception" or not file_enabled
        assert output.out == ""
        assert console.count(body) == 1
        assert (
            console.endswith(f"\n{body}\n")
            if engineering_console
            else console == f"{body}\n"
        )
        assert "lunia.perception" not in console
        engineering = (
            "模型摘要",
            "队列已满",
            "执行失败",
            "严重故障",
            "ValueError: 离线错误",
        )
        for message in engineering:
            assert console.count(message) == int(engineering_console)
        for message in ("普通调试信息", "完整请求与响应"):
            assert console.count(message) == int(engineering_console and debug_enabled)
        assert "第三方调试信息" not in console
        assert [record.name for record in caplog.records] == [external.name]
        path = tmp_path / "logs" / "lunia.log"
        assert path.exists() == file_enabled
        if file_enabled:
            contents = path.read_text(encoding="utf-8")
            for message in (*engineering, "普通调试信息"):
                assert contents.count(message) == 1
            assert contents.count("完整请求与响应") == int(debug_enabled)
            assert body not in contents
            assert "lunia.perception" not in contents
            assert "第三方调试信息" not in contents
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
