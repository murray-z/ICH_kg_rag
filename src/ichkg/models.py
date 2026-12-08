"""采集与图谱的通用数据模型。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SnapshotInfo(BaseModel):
    source_id: str
    url: str
    path: str
    sha256: str
    content_type: str = ""
    size: int = 0
    fetched_at: str = Field(default_factory=utcnow)


class Record(BaseModel):
    """名录级结构化记录，对应 L1 层。"""

    source_id: str
    record_key: str
    name: str
    category: str = ""
    batch: str = ""
    region: str = ""
    protection_unit: str = ""
    project_type: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    snapshot_id: int | None = None


class CrawlStats(BaseModel):
    source_id: str
    started_at: str = Field(default_factory=utcnow)
    finished_at: str | None = None
    status: str = "running"
    files: int = 0
    records: int = 0
    skipped: int = 0
    error: str = ""
