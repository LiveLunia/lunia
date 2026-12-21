import atexit
import logging
from logging.handlers import QueueHandler
from pathlib import Path
from queue import SimpleQueue
from threading import Event

import pytest

from lunia.llm.models import Message, TextPart
from lunia.llm.protocols.trace import RequestLog
from lunia.logging import (
    PERCEPTION_LOGGER_NAME,
    RequestScope,
    _AsyncHandler,
    get_logger,
    get_opt_in_debug_logger,
    request_scope,
    setup_logging,
    trace,
    turn,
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
    monkeypatch.delenv("LUNIA_LLM_RAW", raising=False)
    monkeypatch.delenv("LUNIA_LLM_FORMATTED", raising=False)
    monkeypatch.delenv("LUNIA_LLM_OUTPUT", raising=False)
    monkeypatch.delenv("LUNIA_LLM_PROMPT_CONTEXT", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path))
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


def test_stream_redacts_across_deltas(monkeypatch, caplog):
    monkeypatch.setenv("LUNIA_LLM_RAW", "1")
    caplog.set_level(logging.INFO, logger="lunia")
    with RequestLog("model", "provider", "offline-secret", True) as log:
        for chunk in [
            "<speech>链接htt",
            "ps://host/?signature=",
            "private-token ",
            "da",
            "ta:image/png;base64,",
            "c2VjcmV0 ",
            "offline-",
            "secret</speech>",
        ]:
            log.delta(chunk)
    assert "<speech>" in caplog.text and "</speech>" in caplog.text
    for private in (
        "signature",
        "private-token",
        "base64",
        "c2VjcmV0",
        "offline-",
        "secret",
    ):
        assert private not in caplog.text


def test_slow_handler_does_not_block_stream(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path))
    monkeypatch.setenv("LUNIA_LLM_RAW", "1")
    monkeypatch.setenv("LUNIA_FILE_LOG", "0")
    parent = logging.getLogger("lunia")
    monkeypatch.setattr(parent, "handlers", [])
    monkeypatch.setattr(parent, "propagate", False)
    monkeypatch.setattr(parent, "level", logging.INFO)
    entered, release = Event(), Event()
    records = []

    def slow(self, record):
        entered.set()
        records.append((self.format(record), release.wait(3)))

    monkeypatch.setattr(logging.StreamHandler, "emit", slow)
    setup_logging()
    handler = parent.handlers[0]
    assert isinstance(handler, QueueHandler)
    listener = handler.listener
    assert listener is not None
    try:
        with RequestLog("model", "provider", "offline-key", True) as log:
            log.request([], [], None, None, None, None)
            log.delta("<speech>")
            assert entered.wait(2)
            log.delta("收到</speech>")
    finally:
        release.set()
        atexit.unregister(listener.stop)
        listener.stop()
    assert len(records) == 3 and all(done for _, done in records)
    assert "收到</speech>" in records[1][0]


@pytest.mark.parametrize("raw", [False, True])
@pytest.mark.parametrize("formatted", [False, True])
def test_detail_routes(monkeypatch, tmp_path, capsys, raw, formatted):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path))
    for key, value in {
        "LUNIA_LLM_RAW": str(int(raw)),
        "LUNIA_LLM_FORMATTED": str(int(formatted)),
        "LUNIA_LLM_OUTPUT": "1",
        "LUNIA_LLM_PROMPT_CONTEXT": "1",
        "LUNIA_DEBUG": "0",
        "LUNIA_FILE_LOG": "1",
        "LUNIA_CONSOLE": "perception",
    }.items():
        monkeypatch.setenv(key, value)
    parent = logging.getLogger("lunia")
    monkeypatch.setattr(parent, "handlers", [])
    monkeypatch.setattr(parent, "propagate", False)
    monkeypatch.setattr(parent, "level", logging.INFO)
    setup_logging()
    handler = parent.handlers[0]
    listener = handler.listener if isinstance(handler, QueueHandler) else None
    prompt = "系统\n\n  缩进\nAuthorization: Basic hide-this\napi_key=private-value"
    body = "<speech>第一行\n\n    第二行</speech><unknown/>"
    scope = RequestScope()
    try:
        get_logger(PERCEPTION_LOGGER_NAME).info("[QQ][私聊] 小明: [图片]")
        with turn.set("turn_id=t1 step=1 continuation=True"), request_scope.set(scope):
            with RequestLog("model", "offline", "offline-secret", True) as log:
                log.request(
                    [{"role": "system", "content": prompt}],
                    [Message("system", (TextPart(prompt),))],
                    None,
                    128,
                    0.2,
                    None,
                )
                for char in body:
                    log.delta(char)
                log.reason = "stop"
            trace(
                "Speech: parsed\n  text: %s",
                scope.preview(
                    "offline-secret https://cdn/?sig=secret-value " + "文" * 500
                ),
            )
            scope.flush()
    finally:
        if listener:
            atexit.unregister(listener.stop)
            listener.stop()
        for sink in listener.handlers if listener else parent.handlers:
            sink.close()
    assert capsys.readouterr().err == "[QQ][私聊] 小明: [图片]\n"
    logs = tmp_path / "logs"
    normal = (logs / "lunia.log").read_text(encoding="utf-8")
    assert (
        "LLM COMPLETE" in normal
        and "LLM RAW" not in normal
        and "LLM FORMATTED" not in normal
    )
    assert "第一行" not in normal and "小明" not in normal
    for name, enabled in (("raw", raw), ("formatted", formatted)):
        path = logs / f"llm-{name}.log"
        assert path.exists() == enabled
        if not enabled:
            continue
        detail = path.read_text(encoding="utf-8")
        assert (
            log.request_id in detail and "turn_id=t1 step=1 continuation=True" in detail
        )
        for secret in ("hide-this", "private-value", "offline-secret", "secret-value"):
            assert secret not in detail
        if name == "raw":
            assert "系统\n\n  缩进\n" in detail and "temperature=0.2" in detail
            assert detail.count(body) == 1 and "Speech: parsed" not in detail
        else:
            assert "Speech: parsed" in detail and "文" * 161 not in detail
            assert "<speech>" not in detail and "系统" not in detail


def test_timeout_logs_partial_text(monkeypatch, caplog):
    monkeypatch.setenv("LUNIA_LLM_RAW", "1")
    caplog.set_level(logging.INFO, logger="lunia")
    with pytest.raises(TimeoutError), RequestLog("model", "offline", "", True) as log:
        log.delta("<speech>半句")
        raise TimeoutError("private detail")
    assert "status=timeout" in caplog.text and "<speech>半句" in caplog.text
    assert "private detail" not in caplog.text


def test_backlog_warns_once_and_keeps_engineering_records():
    queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
    handler = _AsyncHandler(queue)
    logger = logging.Logger("lunia.offline")
    logger.addHandler(handler)
    for _ in range(70):
        logger.info("detail", extra={"channel": "raw"})
    logger.error("engineering")
    for _ in range(64):
        assert queue.get_nowait().getMessage() == "detail"
    warning = queue.get_nowait()
    assert warning.levelno == logging.WARNING and not hasattr(warning, "channel")
    assert queue.get_nowait().getMessage() == "engineering"
    logger.info("recovered", extra={"channel": "formatted"})
    assert queue.get_nowait().getMessage() == "recovered"
    assert queue.empty()
