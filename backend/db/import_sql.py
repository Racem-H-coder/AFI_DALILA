"""Convert the official MariaDB/phpMyAdmin dump (data/afi.sql) into a clean SQLite database (data/afi.db).

Usage:
    python backend/db/import_sql.py
"""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SQL_PATH = PROJECT_ROOT / "data" / "afi.sql"
DB_PATH = PROJECT_ROOT / "data" / "afi.db"


def split_sql_statements(sql_text: str) -> list[str]:
    """Split a MySQL dump into top-level SQL statements respecting quoted strings and comments."""
    statements: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False

    i = 0
    n = len(sql_text)
    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if in_backtick:
            buf.append(ch)
            if ch == "`":
                in_backtick = False
            i += 1
            continue

        # Not inside any string or comment
        if ch == "-" and nxt == "-" and (i + 2 < n and sql_text[i + 2] in (" ", "\t", "\r", "\n")):
            in_line_comment = True
            i += 2
            continue
        if ch == "#":
            in_line_comment = True
            i += 1
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue

        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch == "`":
            in_backtick = True
            buf.append(ch)
            i += 1
            continue

        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def convert_mysql_string_escapes(stmt: str) -> str:
    """Convert MySQL backslash escapes inside single-quoted literals to SQLite syntax."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(stmt)

    escape_map = {
        "'": "''",
        '"': '"',
        "\\": "\\",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "0": "",
        "Z": "\x1a",
    }

    while i < n:
        ch = stmt[i]
        if not in_single:
            out.append(ch)
            if ch == "'":
                in_single = True
            i += 1
            continue

        # Inside single-quoted string
        if ch == "\\" and i + 1 < n:
            nxt = stmt[i + 1]
            out.append(escape_map.get(nxt, nxt))
            i += 2
            continue
        if ch == "'":
            if i + 1 < n and stmt[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_single = False
            out.append(ch)
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def convert_create_table(stmt: str) -> str:
    """Transform a MySQL/MariaDB CREATE TABLE statement into valid SQLite DDL."""
    # Remove trailing table options after final closing parenthesis
    last_paren = stmt.rfind(")")
    if last_paren != -1:
        stmt = stmt[: last_paren + 1]

    # Split into header + body lines
    first_paren = stmt.find("(")
    header = stmt[: first_paren + 1]
    body = stmt[first_paren + 1 : -1]

    # Split column/constraint definitions by top-level commas
    defs: list[str] = []
    cur: list[str] = []
    depth = 0
    in_sq = False
    i = 0
    while i < len(body):
        c = body[i]
        if c == "'" and (i == 0 or body[i - 1] != "\\"):
            in_sq = not in_sq
        elif not in_sq:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "," and depth == 0:
                defs.append("".join(cur).strip())
                cur = []
                i += 1
                continue
        cur.append(c)
        i += 1
    if cur:
        last = "".join(cur).strip()
        if last:
            defs.append(last)

    cleaned_defs: list[str] = []
    for d in defs:
        upper = d.upper().lstrip()
        # Skip MySQL-only index/key/constraint clauses (we can add indexes cleanly if needed)
        if re.match(r"^(KEY|INDEX|UNIQUE\s+KEY|UNIQUE\s+INDEX|FULLTEXT\s+KEY|SPATIAL\s+KEY|CONSTRAINT)\b", upper):
            continue

        # Strip CHARACTER SET / COLLATE / UNSIGNED / ZEROFILL / ON UPDATE / COMMENT / AUTO_INCREMENT
        d = re.sub(r"\bCHARACTER\s+SET\s+\w+", "", d, flags=re.I)
        d = re.sub(r"\bCOLLATE\s+\w+", "", d, flags=re.I)
        d = re.sub(r"\bUNSIGNED\b", "", d, flags=re.I)
        d = re.sub(r"\bZEROFILL\b", "", d, flags=re.I)
        d = re.sub(r"\bON\s+UPDATE\s+current_timestamp\(\)", "", d, flags=re.I)
        d = re.sub(r"\bON\s+UPDATE\s+CURRENT_TIMESTAMP\b", "", d, flags=re.I)
        d = re.sub(r"\bAUTO_INCREMENT\b", "", d, flags=re.I)
        d = re.sub(r"\bCOMMENT\s+'(?:[^'\\]|\\.|'')*'", "", d, flags=re.I)

        # Normalize MySQL types to SQLite affinities
        d = re.sub(r"\b(?:tiny|small|medium|big)?int\s*\(\d+\)", "INTEGER", d, flags=re.I)
        d = re.sub(r"\b(?:long|medium|tiny)?text\b", "TEXT", d, flags=re.I)
        d = re.sub(r"\b(?:var)?char\s*\(\d+\)", "TEXT", d, flags=re.I)
        d = re.sub(r"\benum\s*\([^)]*\)", "TEXT", d, flags=re.I)
        d = re.sub(r"\bset\s*\([^)]*\)", "TEXT", d, flags=re.I)
        d = re.sub(r"\bdouble\s*\([^)]*\)", "REAL", d, flags=re.I)
        d = re.sub(r"\bfloat\s*\([^)]*\)", "REAL", d, flags=re.I)
        d = re.sub(r"\bdecimal\s*\([^)]*\)", "REAL", d, flags=re.I)
        d = re.sub(r"\b(?:timestamp|datetime|date|time)\b", "TEXT", d, flags=re.I)
        d = re.sub(r"\b(?:long|medium|tiny)?blob\b", "BLOB", d, flags=re.I)
        d = re.sub(r"\bjson\b", "TEXT", d, flags=re.I)
        d = re.sub(r"\bDEFAULT\s+current_timestamp\(\)", "DEFAULT CURRENT_TIMESTAMP", d, flags=re.I)

        d = re.sub(r"\s+", " ", d).strip()
        if d:
            cleaned_defs.append("  " + d)

    return header + "\n" + ",\n".join(cleaned_defs) + "\n)"


def extract_primary_keys(statements: list[str]) -> dict[str, list[str]]:
    """Collect PRIMARY KEY definitions from ALTER TABLE statements so we can index them."""
    pks: dict[str, list[str]] = {}
    for s in statements:
        m = re.match(r"ALTER\s+TABLE\s+`?(\w+)`?\s+(.+)", s, flags=re.I | re.S)
        if not m:
            continue
        table = m.group(1)
        rest = m.group(2)
        pk_match = re.search(r"ADD\s+PRIMARY\s+KEY\s*\(([^)]+)\)", rest, flags=re.I)
        if pk_match:
            cols = [c.strip().strip("`") for c in pk_match.group(1).split(",")]
            pks[table] = cols
    return pks


def import_sql_to_sqlite(sql_path: Path = SQL_PATH, db_path: Path = DB_PATH) -> list[tuple[str, int]]:
    if not sql_path.exists():
        raise FileNotFoundError(f"SQL dump not found: {sql_path}")

    sql_text = sql_path.read_text(encoding="utf-8", errors="replace")
    statements = split_sql_statements(sql_text)
    pks = extract_primary_keys(statements)

    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode = WAL;")
    cur.execute("PRAGMA synchronous = NORMAL;")
    cur.execute("PRAGMA foreign_keys = OFF;")

    created_tables: list[str] = []
    insert_count = 0

    for stmt in statements:
        upper = stmt.lstrip().upper()
        if upper.startswith("CREATE TABLE"):
            m = re.match(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(\w+)`?", stmt, flags=re.I)
            table_name = m.group(1) if m else "unknown"
            ddl = convert_create_table(stmt)
            try:
                cur.execute(ddl)
                created_tables.append(table_name)
            except sqlite3.Error as exc:
                print(f"[ERROR] Failed CREATE TABLE {table_name}: {exc}\n{ddl[:500]}", file=sys.stderr)
                raise
        elif upper.startswith("INSERT INTO"):
            sqlite_insert = convert_mysql_string_escapes(stmt)
            try:
                cur.execute(sqlite_insert)
                insert_count += 1
            except sqlite3.Error as exc:
                print(f"[ERROR] Failed INSERT: {exc}\n{sqlite_insert[:400]}", file=sys.stderr)
                raise

    # Add unique indexes for primary keys extracted from ALTER TABLE
    for table, cols in pks.items():
        if table in created_tables and cols:
            col_list = ", ".join(f"`{c}`" for c in cols)
            idx_name = f"idx_{table}_pk"
            try:
                cur.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS `{idx_name}` ON `{table}` ({col_list});")
            except sqlite3.Error:
                cur.execute(f"CREATE INDEX IF NOT EXISTS `{idx_name}` ON `{table}` ({col_list});")

    conn.commit()

    # Verify table counts
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;")
    tables = [row[0] for row in cur.fetchall()]
    results: list[tuple[str, int]] = []
    for t in tables:
        cur.execute(f"SELECT COUNT(*) FROM `{t}`;")
        count = cur.fetchone()[0]
        results.append((t, count))

    conn.close()
    print(f"Imported {len(results)} tables ({insert_count} INSERT batches) into {db_path}")
    return results


if __name__ == "__main__":
    summary = import_sql_to_sqlite()
    print("\n=== data/afi.db Table Summary ===")
    total_rows = 0
    for name, cnt in summary:
        total_rows += cnt
        print(f"  {name:<30} {cnt:>8} rows")
    print(f"  {'TOTAL':<30} {total_rows:>8} rows")
