"""RAG 检索索引：图谱子图索引与 BM25 文本索引。

两条检索通道均离线运行，不依赖外部模型或网络：

- 图谱通道读取 ``data/processed/graph/nodes.csv`` 与 ``edges.csv``，并保留清洗产物
  中的原始字段用于精确取值与证据回链；
- 文本通道读取 ``data/processed/clean`` 下的子项正文、项目结构化摘要与线路节点说明，
  按段落切分后建立 BM25 索引。
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ..config import Settings, load_settings

CJK_RE = re.compile(r"[\u3400-\u9fff]")
TOKEN_RE = re.compile(r"[\u3400-\u9fff]+|[A-Za-z0-9]+")
SPACE_RE = re.compile(r"\s+")

PROJECT_TYPES = ("非遗项目", "子项")


def normalize_name(value: Any) -> str:
    return SPACE_RE.sub("", str(value or ""))


def tokenize(text: str) -> list[str]:
    """中文按二元字组切分，英文与数字按词切分。"""
    tokens: list[str] = []
    for match in TOKEN_RE.finditer(str(text or "")):
        token = match.group(0)
        if CJK_RE.search(token):
            if len(token) == 1:
                tokens.append(token)
            else:
                tokens.extend(token[index : index + 2] for index in range(len(token) - 1))
        else:
            tokens.append(token.lower())
    return tokens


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


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@dataclass
class Chunk:
    doc_id: str
    para_id: str
    title: str
    text: str
    entity_id: str
    entity_type: str
    source_url: str = ""
    source_file: str = ""


@dataclass
class GraphEdge:
    edge_id: str
    from_id: str
    to_id: str
    relation: str
    relation_class: str
    source_file: str = ""
    source_field: str = ""
    source_id: str = ""
    source_url: str = ""
    evidence: str = ""
    line: str = ""


class GraphIndex:
    """内存图谱：按节点类型、名称与邻接关系检索子图。"""

    def __init__(self, settings: Settings | None = None) -> None:
        settings = settings or load_settings()
        self.graph_dir = settings.processed_dir / "graph"
        self.clean_dir = settings.processed_dir / "clean"
        self.nodes: dict[str, dict] = {}
        self.edges: list[GraphEdge] = []
        self.by_name: dict[str, list[str]] = defaultdict(list)
        self.by_type: dict[str, list[str]] = defaultdict(list)
        self.out_edges: dict[str, list[GraphEdge]] = defaultdict(list)
        self.in_edges: dict[str, list[GraphEdge]] = defaultdict(list)
        self.projects: dict[str, dict] = {}
        self.items: dict[str, dict] = {}
        self.inheritors: dict[str, dict] = {}
        self.line_nodes: dict[str, dict] = {}
        self.name_tokens: dict[str, set[str]] = {}
        self._load_clean()
        self._load_graph()

    def _load_clean(self) -> None:
        for row in _read_jsonl(self.clean_dir / "projects.jsonl"):
            self.projects[row["entity_id"]] = row
        for row in _read_jsonl(self.clean_dir / "project_items.jsonl"):
            self.items[row["entity_id"]] = row
        for row in _read_jsonl(self.clean_dir / "inheritors.jsonl"):
            self.inheritors[row["entity_id"]] = row
        for row in _read_jsonl(self.clean_dir / "line_nodes.jsonl"):
            self.line_nodes[row["entity_id"]] = row

    def _load_graph(self) -> None:
        for row in _read_csv(self.graph_dir / "nodes.csv"):
            node_id = row.get("node_id", "")
            if not node_id:
                continue
            self.nodes[node_id] = row
            self.by_name[normalize_name(row.get("name"))].append(node_id)
            self.by_type[row.get("node_type", "")].append(node_id)
            self.name_tokens[node_id] = {
                token for token in tokenize(row.get("name")) if len(token) >= 2
            }
        for row in _read_csv(self.graph_dir / "edges.csv"):
            edge = GraphEdge(
                edge_id=row.get("edge_id", ""),
                from_id=row.get("from_id", ""),
                to_id=row.get("to_id", ""),
                relation=row.get("relation", ""),
                relation_class=row.get("relation_class", ""),
                source_file=row.get("source_file", ""),
                source_field=row.get("source_field", ""),
                source_id=row.get("source_id", ""),
                source_url=row.get("source_url", ""),
                evidence=row.get("evidence", ""),
                line=row.get("line", ""),
            )
            if edge.from_id not in self.nodes or edge.to_id not in self.nodes:
                continue
            self.edges.append(edge)
            self.out_edges[edge.from_id].append(edge)
            self.in_edges[edge.to_id].append(edge)

    # ---- 查询 -------------------------------------------------------------

    def nodes_of_type(self, node_type: str) -> list[dict]:
        return [self.nodes[node_id] for node_id in self.by_type.get(node_type, [])]

    def find_project(self, name: str, level: str = "") -> dict | None:
        candidates = [
            self.nodes[node_id]
            for node_id in self.by_name.get(normalize_name(name), [])
            if self.nodes[node_id].get("node_type") in PROJECT_TYPES
        ]
        if level:
            candidates = [node for node in candidates if node.get("level") == level]
        if not candidates:
            query = normalize_name(name)
            if len(query) >= 2:
                candidates = [
                    node
                    for node in self.nodes_of_type("非遗项目")
                    if query in normalize_name(node.get("name"))
                    or normalize_name(node.get("name")) in query
                ]
                if level:
                    candidates = [node for node in candidates if node.get("level") == level]
        if not candidates:
            return None
        projects = [node for node in candidates if node.get("node_type") == "非遗项目"]
        pool = projects or candidates

        def rank(node: dict) -> tuple[int, str]:
            row = self.projects.get(node["node_id"]) or self.items.get(node["node_id"]) or {}
            related = 0 if row.get("shudao_lines") else 1
            return related, node["node_id"]

        return sorted(pool, key=rank)[0]

    def find_inheritor(self, name: str, region: str = "") -> dict | None:
        candidates = [
            self.nodes[node_id]
            for node_id in self.by_name.get(normalize_name(name), [])
            if self.nodes[node_id].get("node_type") == "传承人"
        ]
        if not candidates:
            query = normalize_name(name)
            if len(query) >= 2:
                candidates = [
                    node
                    for node in self.nodes_of_type("传承人")
                    if query in normalize_name(node.get("name"))
                    or normalize_name(node.get("name")) in query
                ]
        if not candidates:
            return None
        if region:
            region = normalize_name(region)
            matched = []
            for node in candidates:
                row = self.inheritors.get(node["node_id"], {})
                values = {
                    normalize_name(row.get("province")),
                    normalize_name(row.get("city")),
                    normalize_name(row.get("county")),
                    normalize_name(row.get("region_raw")),
                }
                if region in values:
                    matched.append(node)
            if matched:
                candidates = matched
        return sorted(candidates, key=lambda node: node["node_id"])[0]

    def find_line_node(self, name: str) -> dict | None:
        candidates = [
            self.nodes[node_id]
            for node_id in self.by_name.get(normalize_name(name), [])
            if self.nodes[node_id].get("node_type") == "线路节点"
        ]
        return candidates[0] if candidates else None

    def search_entities(
        self,
        text: str,
        limit: int = 8,
        types: tuple[str, ...] = ("非遗项目", "子项", "传承人", "蜀道线路", "线路节点"),
    ) -> list[tuple[float, dict]]:
        """按名称与字组重合度召回候选实体，用于大模型实体链接与图谱召回。

        不依赖向量模型：名称被问题包含时优先，其次是问题被名称包含，
        最后按中文二元字组重合度打分。返回值按分数降序。
        """
        query = normalize_name(text)
        query_tokens = {token for token in tokenize(text) if len(token) >= 2}
        scored: list[tuple[float, dict]] = []
        for node_id, node in self.nodes.items():
            if node.get("node_type") not in types:
                continue
            name = normalize_name(node.get("name"))
            if not name:
                continue
            score = 0.0
            if name in query:
                score = 10.0 + min(len(name), 8)
            elif query and query in name:
                score = 7.0 + len(query) / max(len(name), 1)
            else:
                tokens = self.name_tokens.get(node_id, set())
                overlap = len(query_tokens & tokens)
                if overlap:
                    score = (
                        3.0 * overlap / max(len(query_tokens), 1)
                        + overlap / max(len(tokens), 1)
                    )
            if score <= 0:
                continue
            if node.get("level") == "国家级":
                score += 0.2
            scored.append((round(score, 4), node))

        scored.sort(key=lambda pair: (-pair[0], pair[1].get("node_id", "")))
        seen: set[tuple[str, str]] = set()
        results: list[tuple[float, dict]] = []
        for score, node in scored:
            key = (normalize_name(node.get("name")), node.get("node_type", ""))
            if key in seen:
                continue
            seen.add(key)
            results.append((score, node))
            if len(results) >= limit:
                break
        return results

    def out(self, node_id: str, relation: str = "") -> list[GraphEdge]:
        edges = self.out_edges.get(node_id, [])
        return [edge for edge in edges if not relation or edge.relation in relation.split("|")]

    def inc(self, node_id: str, relation: str = "") -> list[GraphEdge]:
        edges = self.in_edges.get(node_id, [])
        return [edge for edge in edges if not relation or edge.relation in relation.split("|")]

    def project_items(self, project_id: str) -> list[dict]:
        ids = [
            edge.to_id
            for edge in self.out(project_id, "包含")
            if self.nodes[edge.to_id].get("node_type") == "子项"
        ]
        return [self.nodes[node_id] for node_id in ids]

    def item_project(self, item_id: str) -> str:
        for edge in self.inc(item_id, "包含"):
            if self.nodes[edge.from_id].get("node_type") == "非遗项目":
                return edge.from_id
        return ""

    def inheritors_of(self, project_id: str) -> list[dict]:
        ids = [
            edge.from_id
            for edge in self.inc(project_id, "传承")
            if self.nodes[edge.from_id].get("node_type") == "传承人"
        ]
        return [self.nodes[node_id] for node_id in ids]

    def project_lines(self, project_id: str) -> list[dict]:
        line_ids: set[str] = set()
        for item in self.project_items(project_id):
            for edge in self.out(item["node_id"], "分布于"):
                target = self.nodes.get(edge.to_id, {})
                if target.get("node_type") == "蜀道线路":
                    line_ids.add(edge.to_id)
        if not line_ids:
            row = self.projects.get(project_id, {})
            for line in row.get("shudao_lines") or []:
                for node_id in self.by_name.get(normalize_name(line), []):
                    if self.nodes[node_id].get("node_type") == "蜀道线路":
                        line_ids.add(node_id)
        return [self.nodes[node_id] for node_id in sorted(line_ids)]

    def project_url(self, project_id: str) -> str:
        for item in self.project_items(project_id):
            row = self.items.get(item["node_id"], {})
            url = row.get("content_url") or row.get("source_url") or item.get("source_url", "")
            if url:
                return url
        return ""

    def subgraph(self, node_id: str, depth: int = 1) -> list[dict]:
        """返回以节点为中心的邻域节点，用于证据展示与自检。"""
        seen = {node_id}
        frontier = {node_id}
        for _ in range(max(depth, 0)):
            next_frontier: set[str] = set()
            for current in frontier:
                for edge in self.out_edges.get(current, []) + self.in_edges.get(current, []):
                    for neighbour in (edge.from_id, edge.to_id):
                        if neighbour not in seen:
                            seen.add(neighbour)
                            next_frontier.add(neighbour)
            frontier = next_frontier
        return [self.nodes[node_id] for node_id in sorted(seen)]


class BM25Index:
    """轻量 BM25，中文使用二元字组。"""

    def __init__(self, chunks: Iterable[Chunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self.term_freqs: list[Counter[str]] = []
        self.doc_lengths: list[int] = []
        document_freq: Counter[str] = Counter()
        for chunk in self.chunks:
            tokens = tokenize(f"{chunk.title} {chunk.text}")
            counts = Counter(tokens)
            self.term_freqs.append(counts)
            self.doc_lengths.append(len(tokens))
            document_freq.update(counts.keys())
        self.document_freq = document_freq
        self.total = len(self.chunks)
        self.avg_length = (
            sum(self.doc_lengths) / self.total if self.total else 0.0
        )

    def search(self, query: str, top_k: int = 8) -> list[tuple[float, Chunk]]:
        terms = tokenize(query)
        if not terms or not self.total:
            return []
        scores: list[tuple[float, Chunk]] = []
        for index, counts in enumerate(self.term_freqs):
            length = self.doc_lengths[index]
            score = 0.0
            for term in set(terms):
                freq = counts.get(term, 0)
                if not freq:
                    continue
                df = self.document_freq.get(term, 0)
                idf = math.log(1 + (self.total - df + 0.5) / (df + 0.5))
                denominator = freq + self.k1 * (
                    1 - self.b + self.b * length / (self.avg_length or 1.0)
                )
                score += idf * freq * (self.k1 + 1) / denominator
            if score > 0:
                scores.append((score, self.chunks[index]))
        scores.sort(key=lambda pair: (-pair[0], pair[1].para_id))
        return scores[:top_k]


def _split_paragraphs(text: str, limit: int = 400, overlap: int = 60) -> list[str]:
    pieces: list[str] = []
    for block in re.split(r"\n+", str(text or "")):
        block = SPACE_RE.sub(" ", block).strip()
        if not block:
            continue
        if len(block) <= limit:
            pieces.append(block)
            continue
        start = 0
        while start < len(block):
            end = min(start + limit, len(block))
            pieces.append(block[start:end])
            if end >= len(block):
                break
            start = max(end - overlap, start + 1)
    return pieces


def build_chunks(settings: Settings | None = None) -> list[Chunk]:
    settings = settings or load_settings()
    clean = settings.processed_dir / "clean"
    projects = _read_jsonl(clean / "projects.jsonl")
    items = _read_jsonl(clean / "project_items.jsonl")
    line_nodes = _read_jsonl(clean / "line_nodes.jsonl")
    project_names = {row["entity_id"]: row.get("name", "") for row in projects}

    chunks: list[Chunk] = []
    for item in items:
        content = item.get("content") or ""
        if not content:
            continue
        title = f"{project_names.get(item.get('project_id'), item.get('name', ''))}｜{item.get('name', '')}"
        if project_names.get(item.get("project_id")) == item.get("name"):
            title = item.get("name", "")
        for index, piece in enumerate(_split_paragraphs(content)):
            chunks.append(
                Chunk(
                    doc_id=item["entity_id"],
                    para_id=f"{item['entity_id']}#p{index + 1}",
                    title=title,
                    text=piece,
                    entity_id=item["entity_id"],
                    entity_type="子项",
                    source_url=item.get("content_url") or item.get("source_url", ""),
                    source_file="project_items.jsonl",
                )
            )

    for project in projects:
        regions = [
            region.get("raw", "")
            for region in project.get("regions") or []
            if region.get("raw")
        ]
        summary = (
            f"《{project.get('name', '')}》是{project.get('level', '')}"
            f"{project.get('category', '')}项目，批次为{project.get('batch', '')}"
            f"（{project.get('batch_year', '')}年公布），申报地区为"
            f"{'、'.join(sorted(set(regions))) or '未标注'}。"
        )
        if project.get("shudao_lines"):
            summary += f"属于蜀道{'、'.join(project['shudao_lines'])}。"
        chunks.append(
            Chunk(
                doc_id=project["entity_id"],
                para_id=f"{project['entity_id']}#summary",
                title=f"《{project.get('name', '')}》",
                text=summary,
                entity_id=project["entity_id"],
                entity_type="非遗项目",
                source_file="projects.jsonl",
            )
        )

    for node in line_nodes:
        text = (
            f"{node.get('name', '')}是{node.get('line', '')}上的{node.get('node_type', '')}，"
            f"位于{node.get('admin', '')}。{node.get('evidence', '')}"
        )
        chunks.append(
            Chunk(
                doc_id=node["entity_id"],
                para_id=f"{node['entity_id']}#desc",
                title=node.get("name", ""),
                text=text,
                entity_id=node["entity_id"],
                entity_type="线路节点",
                source_url=node.get("source_url", ""),
                source_file="line_nodes.jsonl",
            )
        )
    return chunks


def build_text_index(settings: Settings | None = None) -> BM25Index:
    return BM25Index(build_chunks(settings))
