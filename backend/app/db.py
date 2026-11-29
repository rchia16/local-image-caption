import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def new_id() -> str:
    return uuid4().hex


class Database:
    def __init__(self, root: Path):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if root.stat().st_mode & 0o077:
            raise ValueError("State directory must be private (0700)")
        self.path = root / "evidence.sqlite3"
        fd = os.open(self.path, os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDWR, 0o600)
        try:
            mode = os.fstat(fd).st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise ValueError("Database must be a private regular file")
        finally:
            os.close(fd)

    @contextmanager
    def connect(self, write: bool = False):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self):
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("BEGIN IMMEDIATE")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            migrations = sorted(MIGRATIONS.glob("[0-9]*.sql"))
            if version > len(migrations):
                raise RuntimeError("Database requires a newer application")
            for number, file in enumerate(migrations, 1):
                if version >= number:
                    continue
                for statement in file.read_text().split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
            conn.commit()
        finally:
            conn.close()
