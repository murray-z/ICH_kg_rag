"""人工核验的行政区回填层。

部分市级名录只公布项目名与保护单位，没有县区字段。为避免推测，本层读取
``data/processed/manual_regions/regions.jsonl``，仅在公开页面明确写出申报
地区或保护单位所在县区时回填，并保留来源与证据。

记录字段：``match_project``（项目全名）、``city``、``county``、
``source_url``、``evidence``，可选 ``level`` 用于同名项目跨层级消歧。
"""

from __future__ import annotations

import json
from pathlib import Path

from .entities import ProjectItemEntity


def load_region_overrides(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def apply_region_overrides(items: list[ProjectItemEntity], overrides: list[dict]) -> int:
    """按项目全名（可选地市/层级）回填县区，返回生效条目数。"""
    applied = 0
    for record in overrides:
        name = str(record.get("match_project", "") or "").strip()
        county = str(record.get("county", "") or "").strip()
        if not name or not county:
            continue
        city = str(record.get("city", "") or "").strip()
        level = str(record.get("level", "") or "").strip()
        for item in items:
            if item.name != name:
                continue
            if city and item.city and item.city != city:
                continue
            if level and item.level != level:
                continue
            if item.county:
                continue
            item.county = county
            if not item.city and city:
                item.city = city
            item.region_source = "manual_region"
            item.region_note = str(record.get("evidence", "") or "")
            applied += 1
    return applied
