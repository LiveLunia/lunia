import copy
import logging
import os
from pathlib import Path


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


def opt_in_debug_enabled() -> bool:
    return os.getenv("LUNIA_DEBUG") == "1"


class LuniaFormatter(logging.Formatter):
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


def setup_logging() -> None:
    """初始化 Lunia 日志系统."""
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
        log_dir = Path("logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "lunia.log", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.addFilter(lambda record: not _is_perception(record))
        if not debug:
            file_handler.addFilter(
                lambda record: (
                    record.levelno >= logging.INFO
                    or not getattr(record, "lunia_debug_only", False)
                )
            )
        file_handler.setFormatter(
            logging.Formatter(
                fmt="%(levelname)-8s %(asctime)s.%(msecs)03d [%(name)s] %(message)s",
                datefmt="%y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(file_handler)

    logger.setLevel(logging.DEBUG if file_enabled else console_level)
    perception = logging.StreamHandler()
    perception.addFilter(_is_perception)
    perception.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(perception)

    if not perception_only:
        console = logging.StreamHandler()
        console.setLevel(console_level)
        console.addFilter(lambda record: not _is_perception(record))
        console.setFormatter(
            LuniaFormatter(
                fmt="%(levelname)s %(asctime)s.%(msecs)03d [%(name)s] %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        logger.addHandler(console)


def get_logger(name: str) -> logging.Logger:
    """获取 Lunia 模块 Logger."""
    return logging.getLogger(name)


def get_opt_in_debug_logger(name: str) -> logging.LoggerAdapter[logging.Logger]:
    """获取仅在 LUNIA_DEBUG=1 时输出 DEBUG 的模块 Logger。"""
    return logging.LoggerAdapter(get_logger(name), {"lunia_debug_only": True})
