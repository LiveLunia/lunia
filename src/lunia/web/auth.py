"""凭据与会话共用一个事务，CLI 重置也会立即撤销会话。"""

import hashlib
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import time

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError

from lunia.local import restrict_access
from lunia.paths import Home

_hasher = PasswordHasher(type=Type.ID)
COOKIE = "lunia_session"
REMEMBER = 30 * 86400


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class Auth:
    def __init__(self, root: Path):
        self.path = Home(root).admin

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            yield db

    def initialize(self, *, reset: bool = False) -> str | None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=True)
        if self.path.stat().st_size == 0:
            restrict_access(self.path)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS admin (hash TEXT NOT NULL)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS sessions (id BLOB PRIMARY KEY, expires REAL)"
            )
            db.execute("CREATE TABLE IF NOT EXISTS failures (at REAL)")
            if not reset and db.execute("SELECT 1 FROM admin").fetchone():
                return None
            password = secrets.token_urlsafe(24)
            self._replace(db, password)
            return password

    @staticmethod
    def _replace(db: sqlite3.Connection, password: str) -> None:
        db.execute("DELETE FROM admin")
        db.execute("INSERT INTO admin VALUES (?)", (_hasher.hash(password),))
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM failures")

    def valid(self, token: str) -> bool:
        if not token:
            return False
        with self.db() as db:
            return (
                db.execute(
                    "SELECT 1 FROM sessions WHERE id=? AND expires>?",
                    (digest(token), time()),
                ).fetchone()
                is not None
            )

    def revoke(self, token: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE id=?", (digest(token),))

    def authenticate(
        self,
        password: str,
        *,
        remember: bool = False,
        new_password: str | None = None,
        previous: str = "",
    ) -> str:
        with self.db() as db:
            now = time()
            db.execute("DELETE FROM failures WHERE at<=?", (now - 60,))
            if db.execute("SELECT count(*) FROM failures").fetchone()[0] >= 5:
                raise AuthError(429, "rate_limited", "请求过于频繁，请稍后重试")
            if new_password is not None and not self.valid(previous):
                raise AuthError(401, "unauthorized", "请先登录")
            try:
                _hasher.verify(
                    db.execute("SELECT hash FROM admin").fetchone()[0], password
                )
            except VerifyMismatchError:
                db.execute("INSERT INTO failures VALUES (?)", (now,))
            else:
                if new_password is not None:
                    self._replace(db, new_password)
                    return ""
                db.execute("DELETE FROM failures")
                db.execute(
                    "DELETE FROM sessions WHERE expires<=? OR id=?",
                    (now, digest(previous)),
                )
                token = secrets.token_urlsafe(32)
                db.execute(
                    "INSERT INTO sessions VALUES (?,?)",
                    (digest(token), now + (REMEMBER if remember else 43200)),
                )
                return token
        raise AuthError(401, "invalid_password", "管理密码错误")
