"""Dual MariaDB 10.11 / SQLite Database Connector (BNF11).

Provides get_db_connection(db_path=None) returning a unified dict-row connection wrapper:
  - DB_BACKEND=sqlite  -> sqlite3.connect(path) with sqlite3.Row (zero-setup local default)
  - DB_BACKEND=mariadb -> pymysql.connect(..., cursorclass=DictCursor) with automatic
                          '?' -> '%s' placeholder translation outside SQL string literals.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional

from backend.config import settings


def auto_increment_pk(backend: str) -> str:
    """Return dialect-appropriate auto-increment primary key clause (SQLite vs MariaDB 10.11)."""
    return "INT AUTO_INCREMENT PRIMARY KEY" if backend == "mariadb" else "INTEGER PRIMARY KEY AUTOINCREMENT"


def insert_ignore_prefix(backend: str) -> str:
    """Return dialect-appropriate INSERT IGNORE prefix (SQLite vs MariaDB 10.11)."""
    return "INSERT IGNORE INTO" if backend == "mariadb" else "INSERT OR IGNORE INTO"


def unique_key_type(backend: str, length: int = 255) -> str:
    """Return dialect-appropriate UNIQUE string column type (MariaDB requires bounded VARCHAR for UNIQUE indexes)."""
    return f"VARCHAR({length})" if backend == "mariadb" else "TEXT"


def table_columns(conn: UnifiedDBConnection, table_name: str) -> set[str]:
    """Return column names of a table across SQLite and MariaDB 10.11 without SQLite-only PRAGMA."""
    if conn.backend == "mariadb":
        rows = conn.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?",
            (table_name,),
        ).fetchall()
        return {
            (r["COLUMN_NAME"] if isinstance(r, dict) else r[0])
            for r in rows
        }
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {
        (r["name"] if isinstance(r, dict) or hasattr(r, "keys") else r[1])
        for r in rows
    }


def translate_sql_placeholders(sql: str) -> str:
    """Translate SQLite '?' parameter placeholders to PyMySQL '%s' outside string literals.

    Also escapes any literal '%' signs (e.g. LIKE '50%') outside placeholders as '%%' for PyMySQL.
    """
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_double:
            in_single = not in_single
            out.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            out.append(ch)
        elif ch == "\\" and (in_single or in_double) and i + 1 < n:
            out.append(ch)
            out.append(sql[i + 1])
            i += 2
            continue
        elif ch == "?" and not in_single and not in_double:
            out.append("%s")
        elif ch == "%" and not in_single and not in_double:
            out.append("%%")
        elif ch == "%" and (in_single or in_double):
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class UnifiedDBCursor:
    """Thin cursor wrapper exposing consistent dict-accessible rows across SQLite and MariaDB."""

    def __init__(self, raw_cursor: Any, backend: str) -> None:
        self._cur = raw_cursor
        self.backend = backend

    def execute(self, sql: str, params: Any = None) -> "UnifiedDBCursor":
        query = translate_sql_placeholders(sql) if self.backend == "mariadb" else sql
        if params is None:
            self._cur.execute(query)
        else:
            self._cur.execute(query, params)
        return self

    def executemany(self, sql: str, seq_of_params: Iterable[Any]) -> "UnifiedDBCursor":
        query = translate_sql_placeholders(sql) if self.backend == "mariadb" else sql
        self._cur.executemany(query, seq_of_params)
        return self

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return list(self._cur.fetchall())

    @property
    def rowcount(self) -> int:
        return int(getattr(self._cur, "rowcount", -1))

    @property
    def lastrowid(self) -> Any:
        return getattr(self._cur, "lastrowid", None)

    def close(self) -> None:
        self._cur.close()


class UnifiedDBConnection:
    """Unified SQLite / MariaDB 10.11 connection wrapper supporting execute() and context manager."""

    def __init__(self, raw_conn: Any, backend: str) -> None:
        self._conn = raw_conn
        self.backend = backend

    def cursor(self) -> UnifiedDBCursor:
        return UnifiedDBCursor(self._conn.cursor(), self.backend)

    def execute(self, sql: str, params: Any = None) -> UnifiedDBCursor:
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executemany(self, sql: str, seq_of_params: Iterable[Any]) -> UnifiedDBCursor:
        cur = self.cursor()
        cur.executemany(sql, seq_of_params)
        return cur

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "UnifiedDBConnection":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is not None:
            try:
                self._conn.rollback()
            except Exception:
                pass
        else:
            try:
                self._conn.commit()
            except Exception:
                pass
        self.close()


def get_db_connection(db_path: Optional[Path | str] = None) -> UnifiedDBConnection:
    """Return a unified dict-row connection for SQLite (default) or MariaDB 10.11 (BNF11)."""
    backend = (settings.db_backend or "sqlite").strip().lower()
    if backend == "mariadb":
        import pymysql
        import pymysql.cursors

        raw_conn = pymysql.connect(
            host=settings.mariadb_host,
            port=int(settings.mariadb_port),
            user=settings.mariadb_user,
            password=settings.mariadb_password,
            database=settings.mariadb_database,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=False,
        )
        return UnifiedDBConnection(raw_conn, backend="mariadb")

    target_path = Path(db_path) if db_path is not None else settings.db_file
    raw_conn = sqlite3.connect(str(target_path))
    raw_conn.row_factory = sqlite3.Row
    return UnifiedDBConnection(raw_conn, backend="sqlite")
