"""SQLite 采集目录：记录快照、结构化记录与运行批次。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .models import Record, SnapshotInfo, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    content_type TEXT,
    size INTEGER,
    fetched_at TEXT NOT NULL,
    UNIQUE(sha256, path)
);

CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    record_key TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT,
    batch TEXT,
    region TEXT,
    protection_unit TEXT,
    project_type TEXT,
    payload TEXT,
    snapshot_id INTEGER,
    updated_at TEXT NOT NULL,
    UNIQUE(source_id, record_key)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    stats TEXT,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_records_name ON records(name);
CREATE INDEX IF NOT EXISTS idx_snapshots_source ON snapshots(source_id);
"""


class Catalog:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Catalog":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def add_snapshot(self, info: SnapshotInfo) -> int:
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO snapshots
                (source_id, url, path, sha256, content_type, size, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                info.source_id,
                info.url,
                info.path,
                info.sha256,
                info.content_type,
                info.size,
                info.fetched_at,
            ),
        )
        self._conn.commit()
        if cur.lastrowid:
            return int(cur.lastrowid)
        row = self._conn.execute(
            "SELECT id FROM snapshots WHERE sha256 = ? AND path = ?",
            (info.sha256, info.path),
        ).fetchone()
        return int(row["id"])

    def upsert_record(self, record: Record) -> None:
        self._conn.execute(
            """
            INSERT INTO records
                (source_id, record_key, name, category, batch, region,
                 protection_unit, project_type, payload, snapshot_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id, record_key) DO UPDATE SET
                name = excluded.name,
                category = excluded.category,
                batch = excluded.batch,
                region = excluded.region,
                protection_unit = excluded.protection_unit,
                project_type = excluded.project_type,
                payload = excluded.payload,
                snapshot_id = excluded.snapshot_id,
                updated_at = excluded.updated_at
            """,
            (
                record.source_id,
                record.record_key,
                record.name,
                record.category,
                record.batch,
                record.region,
                record.protection_unit,
                record.project_type,
                json.dumps(record.payload, ensure_ascii=False),
                record.snapshot_id,
                utcnow(),
            ),
        )

    def commit(self) -> None:
        self._conn.commit()

    def clear_source_records(self, source_id: str) -> None:
        """清空某数据源的结构化记录，用于全量刷新。"""
        self._conn.execute("DELETE FROM records WHERE source_id = ?", (source_id,))
        self._conn.commit()

    def start_run(self, source_id: str) -> int:
        cur = self._conn.execute(
            "INSERT INTO runs (source_id, started_at, status) VALUES (?, ?, 'running')",
            (source_id, utcnow()),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def finish_run(
        self,
        run_id: int,
        status: str,
        stats: dict[str, Any] | None = None,
        error: str = "",
    ) -> None:
        self._conn.execute(
            "UPDATE runs SET finished_at = ?, status = ?, stats = ?, error = ? WHERE id = ?",
            (utcnow(), status, json.dumps(stats or {}, ensure_ascii=False), error, run_id),
        )
        self._conn.commit()

    def stats(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for table in ("snapshots", "records", "runs"):
            row = self._conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
            result[table] = int(row["n"])
        rows = self._conn.execute(
            "SELECT source_id, COUNT(*) AS n FROM records GROUP BY source_id ORDER BY n DESC"
        ).fetchall()
        result["records_by_source"] = {row["source_id"]: int(row["n"]) for row in rows}
        return result
