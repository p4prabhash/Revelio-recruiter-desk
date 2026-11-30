"""Load the latest Revelio CSV extract into SQLite.

Older snapshots stay on disk. The desk keeps one table per latest file so
recruiters search the same grain the data dictionary describes.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from .config import SENSITIVE_COLUMNS, data_dir


def selected_csvs(folder: Path) -> list[Path]:
    files = []
    for path in sorted(folder.glob("*.csv")):
        name = path.name
        if name.startswith("REFTBL_"):
            files.append(path)
            continue
        if "202509" in name or "202610" in name or "20261111" in name:
            continue
        files.append(path)
    return files


def _table_name(path: Path) -> str:
    return path.stem.lower()


def _drop_sensitive(path: Path, columns: list[str]) -> list[str]:
    stem = path.stem
    # Only the person dimension carries predicted sex and ethnicity.
    if stem.startswith("REVELIO_INDIVIDUAL_USER_") and "_SKILL_" not in stem and "_EDUCATION_" not in stem:
        return [c for c in columns if c not in SENSITIVE_COLUMNS]
    return columns


def load(conn: sqlite3.Connection, folder: Path | None = None) -> dict:
    folder = folder or data_dir()
    if not folder.is_dir():
        raise FileNotFoundError(f"Revelio CSV folder not found: {folder}")

    existing = conn.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type = 'table' AND (name LIKE 'revelio_%' OR name LIKE 'reftbl_%')
        """
    ).fetchall()
    for (name,) in existing:
        conn.execute(f'DROP TABLE IF EXISTS "{name}"')

    counts: dict[str, int] = {}
    for path in selected_csvs(folder):
        with path.open(newline="", encoding="utf-8", errors="replace") as handle:
            reader = csv.DictReader(handle)
            fields = [c for c in (reader.fieldnames or []) if c]
            cols = _drop_sensitive(path, fields)
            if not cols:
                continue
            table = _table_name(path)
            col_sql = ", ".join(f'"{c}" TEXT' for c in cols)
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
            conn.execute(f'CREATE TABLE "{table}" ({col_sql})')
            placeholders = ", ".join("?" for _ in cols)
            quoted = ", ".join(f'"{c}"' for c in cols)
            batch = [tuple(row.get(c) for c in cols) for row in reader]
            if batch:
                conn.executemany(
                    f'INSERT INTO "{table}" ({quoted}) VALUES ({placeholders})',
                    batch,
                )
            counts[table] = len(batch)
            if "USER_ID" in cols:
                conn.execute(f'CREATE INDEX IF NOT EXISTS "ix_{table}_user" ON "{table}" (USER_ID)')
            if "RCID" in cols:
                conn.execute(f'CREATE INDEX IF NOT EXISTS "ix_{table}_rcid" ON "{table}" (RCID)')
            if "JOB_ID" in cols:
                conn.execute(f'CREATE INDEX IF NOT EXISTS "ix_{table}_job" ON "{table}" (JOB_ID)')

    conn.execute(
        "INSERT INTO load_meta (key, value) VALUES ('data_dir', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(folder),),
    )
    conn.commit()
    return {"data_dir": str(folder), "tables": counts}
