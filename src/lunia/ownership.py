"""同一Lunia Home只允许一个角色写入者，随进程退出释放。"""

import sqlite3

from lunia.paths import Home


def acquire(home: Home) -> sqlite3.Connection:
    home.data.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(home.lock, timeout=0)
    try:
        db.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as exc:
        db.close()
        if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
            raise BlockingIOError from exc
        raise
    return db
