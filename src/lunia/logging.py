import atexit
import copy
import logging
import os
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from logging.handlers import QueueHandler, QueueListener
from queue import SimpleQueue

from lunia.paths import Home


def hex_to_ansi(hex_color: str) -> str:
    """将 HEX 颜色转换为 ANSI 24-bit 前景色序列."""
    color = hex_color.lstrip("#")
    r, g, b = (int(color[i : i + 2], 16) for i in (0, 2, 4))
    return f"\033[38;2;{r};{g};{b}m"


LEVEL_COLORS = {
    logging.DEBUG: hex_to_ansi("#9AA0A6"),
    logging.INFO: hex_to_ansi("#66CCFF"),
    logging.WARNING: hex_to_ansi("#E5B84B"),
    logging.ERROR: hex_to_ansi("#E45656"),
    logging.CRITICAL: hex_to_ansi("#E186FF"),
}
RESET = "\033[0m"
LEVEL_NAMES = {
    logging.WARNING: "WARN",
    logging.CRITICAL: "FATAL",
}
PERCEPTION_LOGGER_NAME = "lunia.perception"


def _is_perception(record: logging.LogRecord) -> bool:
    return record.name == PERCEPTION_LOGGER_NAME


def _is_engineering(record: logging.LogRecord) -> bool:
    return not _is_perception(record) and not hasattr(record, "channel")


def opt_in_debug_enabled() -> bool:
    return os.getenv("LUNIA_DEBUG") == "1"


def prompt_enabled() -> bool:
    return os.getenv("LUNIA_LLM_RAW", os.getenv("LUNIA_LLM_PROMPT_CONTEXT")) == "1"


def output_enabled() -> bool:
    return os.getenv("LUNIA_LLM_RAW", os.getenv("LUNIA_LLM_OUTPUT")) == "1"


def formatted_enabled() -> bool:
    return os.getenv("LUNIA_LLM_FORMATTED") == "1"


@dataclass(slots=True)
class RequestScope:
    # Actor 的流末诊断可能晚于协议客户端关闭。
    enabled: bool = field(default_factory=formatted_enabled)
    label: str = ""
    secret: str = field(default="", repr=False)
    lines: list[str] = field(default_factory=list, repr=False)

    def preview(self, text: str) -> str:
        safe = redact(text, self.secret)
        return safe if len(safe) <= 160 else safe[:160] + f"… ({len(text)} chars)"

    def flush(self) -> None:
        if self.lines:
            logging.getLogger("lunia.trace").info(
                "LLM FORMATTED %s\n%s",
                self.label or turn.get(),
                redact("\n".join(self.lines), self.secret),
                extra={"channel": "formatted"},
            )
            self.lines.clear()


request_scope = ContextVar[RequestScope | None]("request_scope", default=None)


conversation = ContextVar[str | None]("conversation", default=None)
turn = ContextVar("llm_turn", default="")


def trace(message: str, *args: object) -> None:
    scope = request_scope.get()
    if scope is not None:
        if scope.enabled:
            scope.lines.append(message % args)
    elif opt_in_debug_enabled():
        logging.getLogger("lunia.trace").debug("%s " + message, turn.get(), *args)


_PRIVATE = re.compile(
    r"""(?i)(?:https?://|data:[^\s,]*;base64,|base64://|\bsk-|authorization["']?\s*[:=]\s*["']?(?:\w+\s+)?|bearer\s+|(?:api[_-]?key|access_token|password)["']?\s*[:=]\s*["']?)[^\s<>"']+"""
)


_credentials: tuple[str, ...] = ()


def protect_credentials(*values: str) -> None:
    global _credentials
    _credentials = tuple(sorted(set(filter(None, values)), key=len, reverse=True))


def redact(text: str, secret: str = "") -> str:
    if secret:
        text = text.replace(secret, "[已隐藏]")
    for value in _credentials:
        text = text.replace(value, "[已隐藏]")
    return _PRIVATE.sub("[已隐藏]", text)


_LONG_ENCODED = re.compile(r"[A-Za-z0-9+/]{128,}={0,2}")


class _SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _LONG_ENCODED.sub("[已隐藏]", redact(super().format(record)))


class _AsyncHandler(QueueHandler):
    def __init__(self, queue: SimpleQueue[logging.LogRecord]) -> None:
        super().__init__(queue)
        self._backlog = queue
        self._dropping = False

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        return copy.copy(record)

    def enqueue(self, record: logging.LogRecord) -> None:
        if not hasattr(record, "channel"):
            super().enqueue(record)
            return
        if self._backlog.qsize() >= 64:
            if not self._dropping:
                self._dropping = True
                record.__dict__.pop("channel")
                record.msg = "日志积压，已省略部分 LLM 详细记录"
                record.args = ()
                record.levelno = logging.WARNING
                record.levelname = "WARNING"
                super().enqueue(record)
            return
        self._dropping = False
        super().enqueue(record)


class LuniaFormatter(_SafeFormatter):
    """Lunia CLI日志格式化器."""

    def format(self, record: logging.LogRecord) -> str:
        new_record = copy.copy(record)
        level = LEVEL_NAMES.get(
            record.levelno,
            record.levelname,
        )
        color = LEVEL_COLORS.get(record.levelno, "")
        new_record.levelname = f"{color}{level.ljust(5)}{RESET}"
        return super().format(new_record)


def setup_logging(home: Home | None = None) -> None:
    """初始化 Lunia 日志系统."""
    log_dir = (home or Home.resolve()).logs
    logger = logging.getLogger("lunia")
    logger.propagate = False

    if logger.handlers:
        return

    debug = opt_in_debug_enabled()
    file_enabled = os.getenv("LUNIA_FILE_LOG") != "0"
    # 文件关闭时，工程诊断仍需要终端作为输出位置。
    perception_only = os.getenv("LUNIA_CONSOLE") == "perception" and file_enabled
    console_level = logging.DEBUG if debug else logging.INFO
    if file_enabled:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "lunia.log", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.addFilter(_is_engineering)
        if not debug:
            file_handler.addFilter(
                lambda record: (
                    record.levelno >= logging.INFO
                    or not getattr(record, "lunia_debug_only", False)
                )
            )
        file_handler.setFormatter(
            _SafeFormatter(
                fmt="%(levelname)-8s %(asctime)s.%(msecs)03d [%(name)s] %(message)s",
                datefmt="%y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(file_handler)

    logger.setLevel(logging.DEBUG if file_enabled else console_level)
    perception = logging.StreamHandler()
    perception.addFilter(_is_perception)
    perception.setFormatter(_SafeFormatter("%(message)s"))
    logger.addHandler(perception)

    if not perception_only:
        console = logging.StreamHandler()
        console.setLevel(console_level)
        console.addFilter(_is_engineering)
        console.setFormatter(
            LuniaFormatter(
                fmt="%(levelname)s %(asctime)s.%(msecs)03d [%(name)s] %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        logger.addHandler(console)

    channels = []
    if prompt_enabled() or output_enabled():
        channels.append("raw")
    if formatted_enabled():
        channels.append("formatted")
    for channel in channels:
        detail = (
            logging.FileHandler(log_dir / f"llm-{channel}.log", encoding="utf-8")
            if file_enabled
            else logging.StreamHandler()
        )
        detail.addFilter(
            lambda record, name=channel: getattr(record, "channel", None) == name
        )
        detail.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(detail)

    if channels:
        queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
        listener = QueueListener(queue, *logger.handlers, respect_handler_level=True)
        handler = _AsyncHandler(queue)
        handler.listener = listener
        logger.handlers = [handler]
        listener.start()
        atexit.register(listener.stop)


def get_logger(name: str) -> logging.Logger:
    """获取 Lunia 模块 Logger."""
    return logging.getLogger(name)


def get_opt_in_debug_logger(name: str) -> logging.LoggerAdapter[logging.Logger]:
    """获取仅在 LUNIA_DEBUG=1 时输出 DEBUG 的模块 Logger。"""
    return logging.LoggerAdapter(get_logger(name), {"lunia_debug_only": True})
