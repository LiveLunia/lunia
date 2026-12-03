import logging

import pytest

from lunia.core.logging import get_logger, get_opt_in_debug_logger, setup_logging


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
    monkeypatch,
    tmp_path,
    capsys,
    caplog,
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
    ordinary = get_logger("lunia.test_logging.ordinary")
    opt_in = get_opt_in_debug_logger("lunia.test_logging.opt_in")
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
        external.debug("第三方调试信息")
        console = capsys.readouterr().err
        assert console.count("模型摘要") == 1
        assert ("普通调试信息" in console) == debug_enabled
        assert ("完整请求与响应" in console) == debug_enabled
        assert "第三方调试信息" not in console
        assert [record.name for record in caplog.records] == [external.name]
        path = tmp_path / "logs" / "lunia.log"
        assert path.exists() == file_enabled
        if file_enabled:
            contents = path.read_text(encoding="utf-8")
            assert contents.count("模型摘要") == 1
            assert "普通调试信息" in contents
            assert ("完整请求与响应" in contents) == debug_enabled
            assert "第三方调试信息" not in contents
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
