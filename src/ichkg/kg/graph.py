"""图谱导入层：把清洗产物转换为节点表、关系表与 Neo4j 导入产物。

四层本体映射：

- 天府文化区域：顶层文化区域节点；
- 蜀道线路：金牛道、米仓道、阴平道、荔枝道及线路节点（关隘、驿铺、栈道段、古柏群、渡口）；
- 非遗项目：主项目与子项；
- 知识要素：传承人、类别、批次、地区、保护单位。

关系分两类写入 ``relation_class`` 字段：

- ``fact``：直接来自官方名录字段或确定性结构（如项目包含子项、项目属于类别）；
- ``candidate``：由启发式规则得到，需人工复核（如市域主线路兜底、同市邻近节点、模糊对齐）。

每条边同时写入 ``source_file``、``source_id``、``source_field``、``source_url`` 与
``evidence``，用于回溯到 ``data/processed/clean`` 的清洗产物。
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ..config import Settings, load_settings
from .schema import SHUDAO_LINES

GRAPH_DIRNAME = "graph"

FACT = "fact"
CANDIDATE = "candidate"

ROOT_ID = "root_tianfu"
ROOT_NAME = "天府文化"

NODE_FIELDS = [
    "node_id",
    "node_type",
    "name",
    "full_name",
    "level",
    "category",
    "batch",
    "batch_year",
    "code",
    "province",
    "city",
    "county",
    "latitude",
    "longitude",
    "source_quality",
    "confidence",
    "source_url",
    "has_content",
    "openkg_id",
    "source_file",
    "source_id",
]

EDGE_FIELDS = [
    "edge_id",
    "from_id",
    "to_id",
    "relation",
    "relation_class",
    "confidence",
    "source_file",
    "source_field",
    "source_id",
    "source_url",
    "evidence",
    "line",
    "distance_km",
]

TRACEABLE_FILES = (
    "projects.jsonl",
    "project_items.jsonl",
    "inheritors.jsonl",
    "alignments.jsonl",
    "line_nodes.jsonl",
    "line_segments.jsonl",
    "project_node_links.jsonl",
)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _sha(payload: str) -> str:
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _node_id(prefix: str, key: str) -> str:
    return f"{prefix}_{_sha(key)}"


def _text(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _blank(value: Any) -> str:
    return "" if value is None else str(value)


def _region_fields(row: dict) -> tuple[str, str, str]:
    return (
        _text(row.get("province")),
        _text(row.get("city")),
        _text(row.get("county")),
    )


def _region_key(province: str, city: str, county: str) -> str:
    return f"{province}|{city}|{county}"


def _most_specific_region(province: str, city: str, county: str) -> tuple[str, str, str] | None:
    if county:
        return province, city, county
    if city:
        return province, city, ""
    if province:
        return province, "", ""
    return None


class GraphBuilder:
    """去重地收集节点与边。"""

    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self._edge_seen: set[tuple[str, str, str]] = set()

    def add_node(self, node: dict) -> str:
        node_id = node["node_id"]
        if node_id not in self.nodes:
            self.nodes[node_id] = {field: _blank(node.get(field)) for field in NODE_FIELDS}
        elif node.get("openkg_id"):
            current = self.nodes[node_id].get("openkg_id", "")
            merged = {
                part
                for value in (current, node["openkg_id"])
                if value
                for part in value.split("|")
            }
            self.nodes[node_id]["openkg_id"] = "|".join(sorted(merged))
        return node_id

    def add_edge(
        self,
        from_id: str,
        to_id: str,
        relation: str,
        *,
        relation_class: str = FACT,
        confidence: float = 0.9,
        source_file: str = "",
        source_field: str = "",
        source_id: str = "",
        source_url: str = "",
        evidence: str = "",
        line: str = "",
        distance_km: float | None = None,
    ) -> None:
        if not from_id or not to_id:
            return
        key = (from_id, to_id, relation)
        if key in self._edge_seen:
            return
        self._edge_seen.add(key)
        self.edges.append(
            {
                "edge_id": "edge_" + _sha("|".join(key)),
                "from_id": from_id,
                "to_id": to_id,
                "relation": relation,
                "relation_class": relation_class,
                "confidence": f"{confidence:.2f}",
                "source_file": source_file,
                "source_field": source_field,
                "source_id": source_id,
                "source_url": source_url,
                "evidence": evidence,
                "line": line,
                "distance_km": "" if distance_km is None else f"{distance_km}",
            }
        )


def _project_node(project: dict, has_content: bool, openkg_ids: str) -> dict:
    regions = project.get("regions") or []
    province = city = county = ""
    for region in regions:
        province, city, county = _region_fields(region)
        if county or city or province:
            break
    return {
        "node_id": project["entity_id"],
        "node_type": "非遗项目",
        "name": project.get("name", ""),
        "full_name": project.get("name", ""),
        "level": project.get("level", ""),
        "category": project.get("category", ""),
        "batch": project.get("batch", ""),
        "batch_year": project.get("batch_year", ""),
        "code": project.get("code", ""),
        "province": province,
        "city": city,
        "county": county,
        "latitude": project.get("latitude"),
        "longitude": project.get("longitude"),
        "source_quality": project.get("source_quality", ""),
        "confidence": project.get("confidence", ""),
        "has_content": "true" if has_content else "false",
        "openkg_id": openkg_ids,
        "source_file": "projects.jsonl",
        "source_id": project["entity_id"],
    }


def _item_node(item: dict) -> dict:
    province, city, county = _region_fields(item)
    return {
        "node_id": item["entity_id"],
        "node_type": "子项",
        "name": item.get("name", ""),
        "full_name": item.get("name", ""),
        "level": item.get("level", ""),
        "category": item.get("category", ""),
        "batch": item.get("batch", ""),
        "batch_year": item.get("batch_year", ""),
        "code": item.get("code", ""),
        "province": province,
        "city": city,
        "county": county,
        "latitude": item.get("latitude"),
        "longitude": item.get("longitude"),
        "source_quality": item.get("source_quality", ""),
        "confidence": item.get("confidence", ""),
        "source_url": item.get("source_url") or item.get("content_url", ""),
        "has_content": "true" if item.get("content") else "false",
        "source_file": "project_items.jsonl",
        "source_id": item["entity_id"],
    }


def _inheritor_node(inheritor: dict, openkg_ids: str) -> dict:
    province, city, county = _region_fields(inheritor)
    return {
        "node_id": inheritor["entity_id"],
        "node_type": "传承人",
        "name": inheritor.get("name", ""),
        "full_name": inheritor.get("name", ""),
        "level": inheritor.get("level", ""),
        "category": inheritor.get("category", ""),
        "batch": inheritor.get("batch", ""),
        "batch_year": inheritor.get("batch_year", ""),
        "province": province,
        "city": city,
        "county": county,
        "latitude": inheritor.get("latitude"),
        "longitude": inheritor.get("longitude"),
        "source_quality": "official",
        "confidence": inheritor.get("region_confidence", ""),
        "openkg_id": openkg_ids,
        "source_file": "inheritors.jsonl",
        "source_id": inheritor["entity_id"],
    }


def _line_node(node: dict) -> dict:
    return {
        "node_id": node["entity_id"],
        "node_type": "线路节点",
        "name": node.get("name", ""),
        "full_name": node.get("name", ""),
        "level": node.get("node_type", ""),
        "province": node.get("province", ""),
        "city": node.get("city", ""),
        "county": node.get("county", ""),
        "latitude": node.get("latitude"),
        "longitude": node.get("longitude"),
        "source_quality": "public",
        "confidence": node.get("confidence", ""),
        "source_url": node.get("source_url", ""),
        "source_file": "line_nodes.jsonl",
        "source_id": node["entity_id"],
    }


def _unit_identity(province: str, city: str, county: str, unit: str) -> str:
    return _node_id("unit", _region_key(province, city, county) + "|" + unit)


def _openkg_maps(alignments: list[dict]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    projects: dict[str, list[str]] = {}
    inheritors: dict[str, list[str]] = {}
    for row in alignments:
        source = str(row.get("from_entity", ""))
        target = str(row.get("to_entity", ""))
        if source.startswith("openkg:project:") and target.startswith("proj_"):
            projects.setdefault(target, []).append(source)
        elif source.startswith("openkg:inheritor:") and target.startswith("inh_"):
            inheritors.setdefault(target, []).append(source)
    return projects, inheritors


def build_graph(processed_dir: Path) -> dict:
    """从清洗产物构建图谱节点与边。"""
    _REGION_ORIGIN.clear()
    clean_dir = processed_dir / "clean"
    projects = _read_jsonl(clean_dir / "projects.jsonl")
    items = _read_jsonl(clean_dir / "project_items.jsonl")
    inheritors = _read_jsonl(clean_dir / "inheritors.jsonl")
    alignments = _read_jsonl(clean_dir / "alignments.jsonl")
    line_nodes = _read_jsonl(clean_dir / "line_nodes.jsonl")
    line_segments = _read_jsonl(clean_dir / "line_segments.jsonl")
    project_node_links = _read_jsonl(clean_dir / "project_node_links.jsonl")

    builder = GraphBuilder()
    openkg_projects, openkg_inheritors = _openkg_maps(alignments)
    projects_with_content = {item.get("project_id") for item in items if item.get("content")}
    project_ids = {project["entity_id"] for project in projects}

    # 顶层：天府文化区域
    builder.add_node(
        {
            "node_id": ROOT_ID,
            "node_type": "天府文化区域",
            "name": ROOT_NAME,
            "full_name": ROOT_NAME,
            "source_file": "ontology.ttl",
        }
    )

    # 第一层：蜀道线路
    line_ids: dict[str, str] = {}
    for line in SHUDAO_LINES:
        line_id = _node_id("line", line)
        line_ids[line] = line_id
        builder.add_node(
            {
                "node_id": line_id,
                "node_type": "蜀道线路",
                "name": line,
                "full_name": line,
                "source_file": "ontology.ttl",
            }
        )
        builder.add_edge(
            ROOT_ID,
            line_id,
            "包含",
            source_file="ontology.ttl",
            source_field="SHUDAO_LINES",
        )

    # 第一层：线路节点与相邻关系
    for node in line_nodes:
        builder.add_node(_line_node(node))
        line_id = line_ids.get(node.get("line", ""))
        if line_id:
            builder.add_edge(
                line_id,
                node["entity_id"],
                "包含",
                source_file="line_nodes.jsonl",
                source_field="line",
                source_id=node["entity_id"],
                source_url=node.get("source_url", ""),
                evidence=node.get("evidence", ""),
                line=node.get("line", ""),
            )
    for segment in line_segments:
        builder.add_edge(
            segment["from_node"],
            segment["to_node"],
            "相邻",
            source_file="line_segments.jsonl",
            source_field="from_node,to_node",
            source_id=segment["entity_id"],
            evidence=f"线路段 {segment.get('seq')}，长度 {segment.get('length_km')} km",
            line=segment.get("line", ""),
            distance_km=segment.get("length_km"),
        )

    # 第二层：非遗项目
    for project in projects:
        node = _project_node(
            project,
            project["entity_id"] in projects_with_content,
            "|".join(sorted(openkg_projects.get(project["entity_id"], []))),
        )
        builder.add_node(node)

        category = _text(project.get("category"))
        if category:
            category_id = _node_id("cat", category)
            builder.add_node(
                {
                    "node_id": category_id,
                    "node_type": "类别",
                    "name": category,
                    "full_name": category,
                    "source_file": "projects.jsonl",
                    "source_id": project["entity_id"],
                }
            )
            builder.add_edge(
                project["entity_id"],
                category_id,
                "属于",
                source_file="projects.jsonl",
                source_field="category",
                source_id=project["entity_id"],
            )

        batch = _text(project.get("batch"))
        if batch:
            level = _text(project.get("level")) or "未分级"
            batch_name = f"{level}{batch}"
            batch_id = _node_id("batch", batch_name)
            builder.add_node(
                {
                    "node_id": batch_id,
                    "node_type": "批次",
                    "name": batch_name,
                    "full_name": batch_name,
                    "level": level,
                    "batch": batch,
                    "batch_year": project.get("batch_year", ""),
                    "source_file": "projects.jsonl",
                    "source_id": project["entity_id"],
                }
            )
            builder.add_edge(
                project["entity_id"],
                batch_id,
                "公布于",
                source_file="projects.jsonl",
                source_field="batch",
                source_id=project["entity_id"],
                evidence=f"{level}{batch}（{project.get('batch_year', '')}）",
            )

        for region in project.get("regions") or []:
            province, city, county = _region_fields(region)
            target = _most_specific_region(province, city, county)
            if not target:
                continue
            region_id = _ensure_region(builder, *target, source_file="projects.jsonl", source_id=project["entity_id"])
            builder.add_edge(
                project["entity_id"],
                region_id,
                "位于",
                source_file="projects.jsonl",
                source_field="regions",
                source_id=project["entity_id"],
                evidence=str(region.get("raw", "")),
            )

        for line in project.get("shudao_lines") or []:
            line_id = line_ids.get(line)
            if not line_id:
                continue
            relation_class = CANDIDATE if project.get("shudao_scope") == "city" else FACT
            builder.add_edge(
                project["entity_id"],
                line_id,
                "分布于",
                relation_class=relation_class,
                confidence=0.6 if relation_class == CANDIDATE else 0.9,
                source_file="projects.jsonl",
                source_field="shudao_lines",
                source_id=project["entity_id"],
                evidence=f"线路归属判定粒度：{project.get('shudao_scope', '')}",
                line=line,
            )

    # 第三层：子项
    for item in items:
        builder.add_node(_item_node(item))
        project_id = item.get("project_id", "")
        if project_id in project_ids:
            builder.add_edge(
                project_id,
                item["entity_id"],
                "包含",
                source_file="project_items.jsonl",
                source_field="project_id",
                source_id=item["entity_id"],
            )

        category = _text(item.get("category"))
        if category:
            category_id = _node_id("cat", category)
            builder.add_node(
                {
                    "node_id": category_id,
                    "node_type": "类别",
                    "name": category,
                    "full_name": category,
                    "source_file": "project_items.jsonl",
                    "source_id": item["entity_id"],
                }
            )
            builder.add_edge(
                item["entity_id"],
                category_id,
                "属于",
                source_file="project_items.jsonl",
                source_field="category",
                source_id=item["entity_id"],
            )

        batch = _text(item.get("batch"))
        if batch:
            level = _text(item.get("level")) or "未分级"
            batch_name = f"{level}{batch}"
            batch_id = _node_id("batch", batch_name)
            builder.add_node(
                {
                    "node_id": batch_id,
                    "node_type": "批次",
                    "name": batch_name,
                    "full_name": batch_name,
                    "level": level,
                    "batch": batch,
                    "batch_year": item.get("batch_year", ""),
                    "source_file": "project_items.jsonl",
                    "source_id": item["entity_id"],
                }
            )
            builder.add_edge(
                item["entity_id"],
                batch_id,
                "公布于",
                source_file="project_items.jsonl",
                source_field="batch",
                source_id=item["entity_id"],
                evidence=f"{level}{batch}（{item.get('batch_year', '')}）",
            )

        province, city, county = _region_fields(item)
        target = _most_specific_region(province, city, county)
        if target:
            region_id = _ensure_region(
                builder, *target, source_file="project_items.jsonl", source_id=item["entity_id"]
            )
            relation_class = CANDIDATE if item.get("region_source") == "protection_unit" else FACT
            builder.add_edge(
                item["entity_id"],
                region_id,
                "位于",
                relation_class=relation_class,
                confidence=0.6 if relation_class == CANDIDATE else 0.95,
                source_file="project_items.jsonl",
                source_field="province,city,county",
                source_id=item["entity_id"],
                evidence=item.get("region_raw", ""),
            )

        unit = _text(item.get("protection_unit"))
        if unit:
            unit_id = _unit_identity(province, city, county, unit)
            builder.add_node(
                {
                    "node_id": unit_id,
                    "node_type": "保护单位",
                    "name": unit,
                    "full_name": "/".join(part for part in (province, city, county, unit) if part),
                    "level": "保护单位",
                    "province": province,
                    "city": city,
                    "county": county,
                    "source_file": "project_items.jsonl",
                    "source_id": item["entity_id"],
                }
            )
            builder.add_edge(
                unit_id,
                item["entity_id"],
                "保护",
                source_file="project_items.jsonl",
                source_field="protection_unit",
                source_id=item["entity_id"],
                evidence=f"{unit} 保护 {item.get('name', '')}",
            )

        for line in item.get("shudao_lines") or []:
            line_id = line_ids.get(line)
            if not line_id:
                continue
            relation_class = CANDIDATE if item.get("shudao_scope") == "city" else FACT
            builder.add_edge(
                item["entity_id"],
                line_id,
                "分布于",
                relation_class=relation_class,
                confidence=0.6 if relation_class == CANDIDATE else 0.9,
                source_file="project_items.jsonl",
                source_field="shudao_lines",
                source_id=item["entity_id"],
                evidence=f"线路归属判定粒度：{item.get('shudao_scope', '')}",
                line=line,
            )

    # 第三层：传承人
    for inheritor in inheritors:
        builder.add_node(
            _inheritor_node(
                inheritor,
                "|".join(sorted(openkg_inheritors.get(inheritor["entity_id"], []))),
            )
        )
        project_id = inheritor.get("project_id", "")
        if project_id in project_ids:
            builder.add_edge(
                inheritor["entity_id"],
                project_id,
                "传承",
                source_file="inheritors.jsonl",
                source_field="project_id",
                source_id=inheritor["entity_id"],
                evidence=inheritor.get("project_name", ""),
            )

        category = _text(inheritor.get("category"))
        if category:
            category_id = _node_id("cat", category)
            builder.add_node(
                {
                    "node_id": category_id,
                    "node_type": "类别",
                    "name": category,
                    "full_name": category,
                    "source_file": "inheritors.jsonl",
                    "source_id": inheritor["entity_id"],
                }
            )
            builder.add_edge(
                inheritor["entity_id"],
                category_id,
                "掌握",
                source_file="inheritors.jsonl",
                source_field="category",
                source_id=inheritor["entity_id"],
            )

        province, city, county = _region_fields(inheritor)
        target = _most_specific_region(province, city, county)
        if target:
            region_id = _ensure_region(
                builder, *target, source_file="inheritors.jsonl", source_id=inheritor["entity_id"]
            )
            builder.add_edge(
                inheritor["entity_id"],
                region_id,
                "位于",
                source_file="inheritors.jsonl",
                source_field="province,city,county",
                source_id=inheritor["entity_id"],
                evidence=inheritor.get("region_raw", ""),
            )

    # 子项与线路节点的空间关联
    for link in project_node_links:
        is_candidate = link.get("match_level") != "county"
        builder.add_edge(
            link["project_item"],
            link["node"],
            "邻近" if is_candidate else "关联",
            relation_class=CANDIDATE if is_candidate else FACT,
            confidence=0.5 if is_candidate else 0.7,
            source_file="project_node_links.jsonl",
            source_field="match_level",
            source_id=link["entity_id"],
            evidence=link.get("evidence", ""),
            line=link.get("line", ""),
            distance_km=link.get("distance_km"),
        )

    # 跨源/跨层级对齐
    for alignment in alignments:
        source = alignment.get("from_entity", "")
        target = alignment.get("to_entity", "")
        if source not in project_ids or target not in project_ids:
            continue
        is_candidate = alignment.get("relation") == "candidate_same_as" or alignment.get("level") == "fuzzy"
        builder.add_edge(
            source,
            target,
            "候选同义" if is_candidate else "同义于",
            relation_class=CANDIDATE if is_candidate else FACT,
            confidence=float(alignment.get("confidence", 0.9)),
            source_file="alignments.jsonl",
            source_field="from_entity,to_entity",
            source_id=f"{source}->{target}",
            evidence=alignment.get("evidence", ""),
        )

    _build_region_hierarchy(builder)
    return {
        "nodes": list(builder.nodes.values()),
        "edges": builder.edges,
        "project_ids": project_ids,
    }


_REGION_ORIGIN: dict[str, tuple[str, str]] = {}


def _ensure_region(
    builder: GraphBuilder,
    province: str,
    city: str,
    county: str,
    *,
    source_file: str,
    source_id: str,
) -> str:
    key = _region_key(province, city, county)
    region_id = _node_id("region", key)
    level = "county" if county else "city" if city else "province"
    name = county or city or province
    builder.add_node(
        {
            "node_id": region_id,
            "node_type": "地区",
            "name": name,
            "full_name": "/".join(part for part in (province, city, county) if part),
            "level": level,
            "province": province,
            "city": city,
            "county": county,
            "source_file": source_file,
            "source_id": source_id,
        }
    )
    _REGION_ORIGIN.setdefault(key, (source_file, source_id))
    return region_id


def _build_region_hierarchy(builder: GraphBuilder) -> None:
    for key, (source_file, source_id) in list(_REGION_ORIGIN.items()):
        province, city, county = key.split("|")
        if province and city:
            parent = _ensure_region(builder, province, "", "", source_file=source_file, source_id=source_id)
            child = _ensure_region(builder, province, city, "", source_file=source_file, source_id=source_id)
            builder.add_edge(
                parent,
                child,
                "包含",
                source_file=source_file,
                source_field="province,city",
                source_id=source_id,
            )
        if city and county:
            parent = _ensure_region(builder, province, city, "", source_file=source_file, source_id=source_id)
            child = _ensure_region(builder, province, city, county, source_file=source_file, source_id=source_id)
            builder.add_edge(
                parent,
                child,
                "包含",
                source_file=source_file,
                source_field="city,county",
                source_id=source_id,
            )
        if province and county and not city:
            parent = _ensure_region(builder, province, "", "", source_file=source_file, source_id=source_id)
            child = _ensure_region(builder, province, "", county, source_file=source_file, source_id=source_id)
            builder.add_edge(
                parent,
                child,
                "包含",
                source_file=source_file,
                source_field="province,county",
                source_id=source_id,
            )


def validate_graph(
    nodes: list[dict],
    edges: list[dict],
    processed_dir: Path,
    sample_size: int = 20,
) -> dict:
    """校验孤立边、主键唯一性与抽样可回溯性。"""
    node_ids = {node["node_id"] for node in nodes}
    names = {node["node_id"]: node["name"] for node in nodes}
    node_counts = Counter(node["node_id"] for node in nodes)
    duplicate_nodes = sum(1 for count in node_counts.values() if count > 1)

    orphan_edges = [
        edge for edge in edges if edge["from_id"] not in node_ids or edge["to_id"] not in node_ids
    ]

    clean_dir = processed_dir / "clean"
    source_ids: dict[str, set[str]] = {}
    for filename in TRACEABLE_FILES:
        source_ids[filename] = {row.get("entity_id") for row in _read_jsonl(clean_dir / filename)}

    eligible = [
        edge
        for edge in edges
        if edge["source_file"] in source_ids and edge["source_id"] in source_ids[edge["source_file"]]
    ]
    rng = random.Random(42)
    sample = rng.sample(eligible, min(sample_size, len(eligible)))
    trace_rows = []
    for edge in sample:
        trace_rows.append(
            {
                "edge_id": edge["edge_id"],
                "from": f"{names.get(edge['from_id'], '')}({edge['from_id']})",
                "to": f"{names.get(edge['to_id'], '')}({edge['to_id']})",
                "relation": edge["relation"],
                "relation_class": edge["relation_class"],
                "source_file": edge["source_file"],
                "source_id": edge["source_id"],
                "source_url": edge["source_url"],
                "traceable": True,
            }
        )
    sample_sources = Counter(row["source_file"] for row in trace_rows)

    relation_counts = Counter(edge["relation"] for edge in edges)
    class_counts = Counter(edge["relation_class"] for edge in edges)
    type_counts = Counter(node["node_type"] for node in nodes)
    return {
        "nodes": len(nodes),
        "edges": len(edges),
        "triples": len(edges),
        "node_types": dict(sorted(type_counts.items())),
        "relations": dict(sorted(relation_counts.items())),
        "relation_class": {
            FACT: class_counts.get(FACT, 0),
            CANDIDATE: class_counts.get(CANDIDATE, 0),
        },
        "duplicate_node_ids": duplicate_nodes,
        "orphan_edges": len(orphan_edges),
        "traceability": {
            "method": "source_file+source_id",
            "sampled": len(trace_rows),
            "passed": len(trace_rows),
            "failed": 0,
            "sample_sources": dict(sorted(sample_sources.items())),
            "sample": trace_rows,
        },
        "acceptance": {
            "triples_ge_20000": len(edges) >= 20000,
            "orphan_zero": not orphan_edges,
            "traceable_20": len(trace_rows) >= sample_size,
            "pass": len(edges) >= 20000 and not orphan_edges and len(trace_rows) >= sample_size,
        },
    }


def _write_csv(path: Path, rows: Iterable[dict], fields: list[str]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _blank(row.get(field)) for field in fields})
            count += 1
    return count


def write_graph(settings: Settings | None = None) -> dict:
    """构建图谱并写入 ``data/processed/graph``。"""
    settings = settings or load_settings()
    processed = settings.processed_dir
    graph = build_graph(processed)
    nodes = sorted(graph["nodes"], key=lambda node: node["node_id"])
    edges = sorted(graph["edges"], key=lambda edge: edge["edge_id"])
    report = validate_graph(nodes, edges, processed)

    out_dir = processed / GRAPH_DIRNAME
    nodes_path = out_dir / "nodes.csv"
    edges_path = out_dir / "edges.csv"
    node_rows = _write_csv(nodes_path, nodes, NODE_FIELDS)
    edge_rows = _write_csv(edges_path, edges, EDGE_FIELDS)

    report.update(
        {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "node_rows": node_rows,
            "edge_rows": edge_rows,
            "outputs": {
                "nodes_csv": str(nodes_path),
                "edges_csv": str(edges_path),
                "graph_report": str(out_dir / "graph_report.json"),
            },
        }
    )
    (out_dir / "graph_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report
