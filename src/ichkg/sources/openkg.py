"""OpenKG 中国非物质文化遗产知识图谱适配器。

数据为两列“Cypher 风格”文本，按行描述节点与关系。
"""

from __future__ import annotations

import json
import re

from ..models import Record
from ..normalize import parse_batch, stable_key
from .base import BaseAdapter, CrawlResult

RESOURCES = {
    "nodes": "http://data.openkg.cn/dataset/9fd05783-f6ff-447d-89b3-52ab7db4c1cd/resource/bb1744d5-3a77-4f58-ade1-c776895e5f80/download/nodes.csv",
    "relationships": "http://data.openkg.cn/dataset/9fd05783-f6ff-447d-89b3-52ab7db4c1cd/resource/efcf9d68-91ad-4b72-9794-fa01f3e929a7/download/relationships.csv",
}

_REL_RE = re.compile(
    r"^\(:([^\s{]+)\s*\{([^{}]*)\}\)-\[:([^\]]+)\]->\(:([^\s{]+)\s*\{([^{}]*)\}\)$"
)
_NODE_RE = re.compile(r"^\(:([^\s{]+)\s*\{([^{}]*)\}\)$")
_ATTR_SPLIT_RE = re.compile(r",\s*(?=[A-Za-z_]+:)")


def _clean(line: str) -> str:
    line = line.strip().rstrip(",")
    if line.startswith('"') and line.endswith('"'):
        line = line[1:-1]
    return line


def _parse_attrs(raw: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for part in _ATTR_SPLIT_RE.split(raw):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        key = key.strip()
        if key:
            attrs[key] = value.strip()
    return attrs


def parse_node(line: str) -> dict[str, object] | None:
    match = _NODE_RE.match(_clean(line))
    if not match:
        return None
    label, raw = match.groups()
    attrs = _parse_attrs(raw)
    return {"type": label, "attrs": attrs, "name": attrs.get("name", "")}


def parse_relation(line: str) -> dict[str, object] | None:
    match = _REL_RE.match(_clean(line))
    if not match:
        return None
    start_label, start_raw, rel, end_label, end_raw = match.groups()
    return {
        "start_type": start_label,
        "start": _parse_attrs(start_raw),
        "rel": rel,
        "end_type": end_label,
        "end": _parse_attrs(end_raw),
    }


def parse_openkg_csv(text: str) -> tuple[list[dict], list[dict]]:
    nodes: list[dict] = []
    relations: list[dict] = []
    for line in text.splitlines():
        raw = line.strip()
        if not raw or raw in {"n", "p"}:
            continue
        relation = parse_relation(raw)
        if relation:
            relations.append(relation)
            continue
        node = parse_node(raw)
        if node:
            nodes.append(node)
    return nodes, relations


class OpenKGAdapter(BaseAdapter):
    source_id = "openkg_ich"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / "openkg"
        out_dir.mkdir(parents=True, exist_ok=True)

        result = CrawlResult(source_id=self.source_id)
        for name, url in RESOURCES.items():
            download = self.fetcher.download(self.source_id, url, filename=f"{name}.csv")
            text = download.content.decode("utf-8-sig")
            nodes, relations = parse_openkg_csv(text)

            records = [
                row
                for row in nodes
                if row["type"] in {"非遗项目", "传承人"} and row.get("name")
            ]
            with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as fh:
                for row in nodes:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                for row in relations:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")

            if name == "nodes":
                self.catalog.clear_source_records(self.source_id)
                for row in records:
                    self.catalog.upsert_record(self._to_record(row, download.snapshot_id))
                self.catalog.commit()

            result.files += 1
            result.records += len(records) if name == "nodes" else 0
            result.extra[f"{name}_nodes"] = len(nodes)
            result.extra[f"{name}_relations"] = len(relations)

        return result

    def _to_record(self, row: dict, snapshot_id: int | None) -> Record:
        attrs: dict[str, str] = row["attrs"]  # type: ignore[assignment]
        entity_type = str(row["type"])
        name = attrs.get("name", "")
        region = attrs.get("region", "")
        batch = parse_batch(attrs.get("batch", ""))
        return Record(
            source_id=self.source_id,
            record_key=stable_key(
                entity_type,
                attrs.get("id", ""),
                name,
                region,
                batch,
            ),
            name=name,
            category=attrs.get("category", ""),
            batch=batch,
            region=region,
            protection_unit=attrs.get("protection_unit", ""),
            project_type=entity_type,
            payload={"type": entity_type, **attrs},
            snapshot_id=snapshot_id,
        )
