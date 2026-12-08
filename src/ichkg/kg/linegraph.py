"""蜀道线路节点层。

输入 ``data/processed/shudao_nodes/nodes.jsonl``：人工核验的线路节点
（关隘、驿铺、栈道段、古柏群、渡口），每条带坐标、来源与证据。

输出三份产物，均由 ``run_clean`` 写入 ``data/processed/clean``：

- ``line_nodes.jsonl``：校验后的线路节点；
- ``line_segments.jsonl``：同一线路上相邻节点构成的线路段；
- ``project_node_links.jsonl``：走廊项目与节点的空间关联。

节点只表达“线路上的公开地点”，不是项目实际点位；关联规则按同一县区
或同市且距离 ≤25km 判定，并显式记录匹配层级与依据。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Iterable

from ..normalize.region import parse_region_piece
from .entities import LineNode, LineSegment, ProjectItemEntity, ProjectNodeLink

NODE_TYPES = ("关隘", "驿铺", "栈道段", "古柏群", "渡口")
LINE_NAMES = ("金牛道", "荔枝道", "米仓道", "阴平道")

# 市级关联的空间阈值：两处相距过远时不再视为同一线路节点周边
CITY_LINK_MAX_KM = 25.0


def _stable(parts: Iterable[str]) -> str:
    return hashlib.sha1("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_line_nodes(path: Path) -> list[dict]:
    """读取节点原始记录，兼容 lat/lon 与 latitude/longitude 两种写法。"""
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


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(a))


def _normalize_node(row: dict, index: int) -> LineNode | None:
    name = str(row.get("name", "") or "").strip()
    node_type = str(row.get("node_type", "") or "").strip()
    line = str(row.get("line", "") or "").strip()
    lat = _number(row.get("lat", row.get("latitude")))
    lon = _number(row.get("lon", row.get("longitude")))
    if not name or node_type not in NODE_TYPES or line not in LINE_NAMES:
        return None
    if lat is None or lon is None or not (28 <= lat <= 35 and 103 <= lon <= 110):
        return None
    admin = str(row.get("admin", "") or "").strip()
    region = parse_region_piece(admin)
    seq = row.get("seq")
    try:
        seq_value = int(seq)
    except (TypeError, ValueError):
        seq_value = index
    return LineNode(
        entity_id="node_" + _stable((line, name)),
        name=name,
        node_type=node_type,
        line=line,
        admin=admin,
        province=region.province,
        city=region.city,
        county=region.county,
        seq=seq_value,
        latitude=lat,
        longitude=lon,
        coord_source=str(row.get("coord_source", "") or ""),
        source_url=str(row.get("source_url", "") or ""),
        evidence=str(row.get("evidence", "") or ""),
        confidence=str(row.get("confidence", "") or "medium"),
    )


def build_line_graph(items: list[ProjectItemEntity], rows: list[dict]) -> dict:
    """校验节点并生成线路段与项目关联，返回可写入 JSONL 的对象集合与统计。"""
    nodes: list[LineNode] = []
    invalid = 0
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows):
        node = _normalize_node(row, index)
        if node is None:
            invalid += 1
            continue
        key = (node.line, node.name)
        if key in seen:
            continue
        seen.add(key)
        nodes.append(node)

    by_line: dict[str, list[LineNode]] = {line: [] for line in LINE_NAMES}
    for node in nodes:
        by_line[node.line].append(node)
    for line_nodes in by_line.values():
        line_nodes.sort(key=lambda node: (node.seq, node.name))

    segments: list[LineSegment] = []
    for line, line_nodes in by_line.items():
        for position, (start, end) in enumerate(zip(line_nodes, line_nodes[1:]), start=1):
            if start.latitude is None or end.latitude is None:
                continue
            segments.append(
                LineSegment(
                    entity_id="seg_" + _stable((line, start.entity_id, end.entity_id)),
                    line=line,
                    from_node=start.entity_id,
                    to_node=end.entity_id,
                    seq=position,
                    length_km=round(
                        _haversine(
                            start.latitude, start.longitude, end.latitude, end.longitude
                        ),
                        1,
                    ),
                )
            )

    corridor = [item for item in items if item.shudao_lines]
    links: list[ProjectNodeLink] = []
    seen_links: set[tuple[str, str]] = set()
    for item in corridor:
        if item.latitude is None or item.longitude is None:
            continue
        for node in nodes:
            if node.line not in item.shudao_lines:
                continue
            match_level = ""
            distance: float | None = None
            if node.county and item.county and node.county == item.county:
                match_level = "county"
            elif node.city and item.city and node.city == item.city:
                distance = round(
                    _haversine(item.latitude, item.longitude, node.latitude, node.longitude), 1
                )
                if distance <= CITY_LINK_MAX_KM:
                    match_level = "city"
            if not match_level:
                continue
            key = (item.entity_id, node.entity_id)
            if key in seen_links:
                continue
            seen_links.add(key)
            if match_level == "county":
                evidence = f"项目申报地区与节点同属{node.county}，且同属{node.line}"
                confidence = "medium"
            else:
                evidence = (
                    f"项目申报地区与节点同属{node.city}，相距 {distance} km，且同属{node.line}"
                )
                confidence = "low"
            links.append(
                ProjectNodeLink(
                    entity_id="link_" + _stable((item.entity_id, node.entity_id)),
                    project_item=item.entity_id,
                    node=node.entity_id,
                    line=node.line,
                    relation="same_area",
                    match_level=match_level,
                    distance_km=distance,
                    confidence=confidence,
                    evidence=evidence,
                )
            )

    per_line: dict[str, int] = {line: len(line_nodes) for line, line_nodes in by_line.items()}
    per_type: dict[str, int] = {}
    for node in nodes:
        per_type[node.node_type] = per_type.get(node.node_type, 0) + 1
    return {
        "nodes": nodes,
        "segments": segments,
        "links": links,
        "stats": {
            "nodes": len(nodes),
            "invalid_rows": invalid,
            "segments": len(segments),
            "project_links": len(links),
            "nodes_per_line": dict(sorted(per_line.items())),
            "nodes_per_type": dict(sorted(per_type.items())),
            "lines_with_min_nodes": sum(1 for count in per_line.values() if count >= 5),
            "root": (nodes[0].source_url if nodes else ""),
        },
    }
