import asyncio

from lunia.core.runtime import main as runtime_main


def main() -> None:
    try:
        asyncio.run(runtime_main())
    except KeyboardInterrupt:
        print("\nLunia 已停止。")
