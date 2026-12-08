"""图谱浏览 API 的纯函数层：概览、节点详情、邻居、路径与搜索。

这些函数只依赖 ``GraphIndex``，不依赖 FastAPI，便于直接测试；后续切换到
Neo4j 时保持返回结构不变即可。
"""

from __future__ import annotations

from collections import Counter, deque
from typing import Any

from ..rag.index import GraphIndex, normalize_name

LAYERS = ("line", "project", "region")

_TYPE_ORDER = {
    "非遗项目": 0,
    "蜀道线路": 1,
    "线路节点": 2,
    "传承人": 3,
    "子项": 4,
}


def _node_payload(node: dict, size: int = 10) -> dict[str, Any]:
    return {
        "id": node.get("node_id", ""),
        "label": node.get("name", ""),
        "type": node.get("node_type", ""),
        "level": node.get("level", ""),
        "category": node.get("category", ""),
        "city": node.get("city", ""),
        "county": node.get("county", ""),
        "hasContent": node.get("has_content") == "true",
        "size": size,
    }


def _edge_payload(edge, label: str = "") -> dict[str, Any]:
    return {
        "id": edge.edge_id,
        "source": edge.from_id,
        "target": edge.to_id,
        "label": label or edge.relation,
        "relation": edge.relation,
        "relationClass": edge.relation_class,
        "line": edge.line,
    }


def _synthetic_edge(source: str, target: str, relation: str, line: str = "") -> dict[str, Any]:
    return {
        "id": f"syn_{source}_{target}_{relation}",
        "source": source,
        "target": target,
        "label": relation,
        "relation": relation,
        "relationClass": "fact",
        "line": line,
    }


def _line_nodes(graph: GraphIndex, line_name: str = "") -> list[dict]:
    nodes = graph.nodes_of_type("蜀道线路")
    if line_name:
        nodes = [node for node in nodes if node.get("name") == line_name]
    return nodes


def _round_nodes(graph: GraphIndex, lines: list[dict]) -> list[dict]:
    ids = {"root_tianfu"} | {line["node_id"] for line in lines}
    for line in lines:
        for edge in graph.out(line["node_id"], "包含"):
            if graph.nodes.get(edge.to_id, {}).get("node_type") == "线路节点":
                ids.add(edge.to_id)
    return [graph.nodes[node_id] for node_id in sorted(ids) if node_id in graph.nodes]


def _corridor_projects(graph: GraphIndex, line_name: str = "") -> list[dict]:
    projects = []
    for project in graph.projects.values():
        lines = project.get("shudao_lines") or []
        if not lines:
            continue
        if line_name and line_name not in lines:
            continue
        node = graph.nodes.get(project["entity_id"])
        if node is not None:
            merged = dict(node)
            merged["shudao_lines"] = lines
            merged["regions"] = project.get("regions") or []
            projects.append(merged)
    return projects


def _project_city(project: dict) -> str:
    for region in project.get("regions") or []:
        if region.get("city"):
            return region["city"]
    return ""


def overview(graph: GraphIndex, layer: str = "line", line: str = "") -> dict[str, Any]:
    layer = layer if layer in LAYERS else "line"
    lines = _line_nodes(graph, line)
    nodes: list[dict] = []
    edges: list[dict] = []

    for current in lines:
        for edge in graph.out(current["node_id"], "包含"):
            target = graph.nodes.get(edge.to_id, {})
            if target.get("node_type") == "线路节点":
                edges.append(_edge_payload(edge))

    root = graph.nodes.get("root_tianfu")
    if root:
        nodes.append(_node_payload(root, 22))
        for current in lines:
            edges.append(_synthetic_edge("root_tianfu", current["node_id"], "包含"))

    line_ids = {current["node_id"] for current in lines}
    for current in lines:
        nodes.append(_node_payload(current, 18))
    if layer == "line":
        for node in _round_nodes(graph, lines):
            if node["node_id"] not in {"root_tianfu"} and node["node_id"] not in line_ids:
                nodes.append(_node_payload(node, 12))
    elif layer == "project":
        existing = {node["id"] for node in nodes}
        for node in _round_nodes(graph, lines):
            if node["node_id"] not in existing:
                nodes.append(_node_payload(node, 12))
        for project in _corridor_projects(graph, line):
            nodes.append(_node_payload(project, 8))
            for line_name in project.get("shudao_lines") or []:
                line_id = next(
                    (item["node_id"] for item in lines if item.get("name") == line_name),
                    "",
                )
                if line_id:
                    edges.append(
                        _synthetic_edge(project["node_id"], line_id, "分布于", line_name)
                    )
    else:
        buckets: Counter[str] = Counter()
        for project in _corridor_projects(graph, line):
            city = _project_city(project)
            if city:
                buckets[city] += 1
        for city, count in buckets.most_common(40):
            city_id = f"city_{normalize_name(city)}"
            nodes.append(
                {
                    "id": city_id,
                    "label": city,
                    "type": "地区",
                    "level": "市域",
                    "category": "",
                    "city": city,
                    "county": "",
                    "hasContent": False,
                    "size": min(34, 10 + count // 2),
                }
            )
            for line_name in {name for project in _corridor_projects(graph, line) for name in project.get("shudao_lines") or []}:
                line_id = next(
                    (item["node_id"] for item in lines if item.get("name") == line_name),
                    "",
                )
                if line_id and any(
                    _project_city(project) == city and line_name in (project.get("shudao_lines") or [])
                    for project in _corridor_projects(graph, line)
                ):
                    edges.append(_synthetic_edge(line_id, city_id, "关联", line_name))

    node_ids = {node["id"] for node in nodes}
    edges = [edge for edge in edges if edge["source"] in node_ids and edge["target"] in node_ids]
    seen: set[str] = set()
    unique_edges = []
    for edge in edges:
        if edge["id"] in seen:
            continue
        seen.add(edge["id"])
        unique_edges.append(edge)
    return {"layer": layer, "line": line, "nodes": nodes, "edges": unique_edges}


def node_detail(graph: GraphIndex, node_id: str) -> dict[str, Any] | None:
    node = graph.nodes.get(node_id)
    if node is None:
        return None
    payload = _node_payload(node, 12)
    payload["attributes"] = {
        key: value
        for key, value in node.items()
        if value and key not in {"node_id", "name", "full_name"}
    }
    project = graph.projects.get(node_id)
    if project:
        payload["attributes"]["regions"] = project.get("regions") or []
        payload["attributes"]["shudao_lines"] = project.get("shudao_lines") or []
        payload["attributes"]["item_count"] = len(graph.project_items(node_id))
        payload["attributes"]["inheritor_count"] = len(graph.inheritors_of(node_id))
    relations = []
    for edge in graph.out_edges.get(node_id, []) + graph.in_edges.get(node_id, []):
        other_id = edge.to_id if edge.from_id == node_id else edge.from_id
        other = graph.nodes.get(other_id, {})
        relations.append(
            {
                "edge_id": edge.edge_id,
                "relation": edge.relation,
                "relation_class": edge.relation_class,
                "direction": "out" if edge.from_id == node_id else "in",
                "other_id": other_id,
                "other_name": other.get("name", ""),
                "other_type": other.get("node_type", ""),
                "source_url": edge.source_url,
                "evidence": edge.evidence,
            }
        )
    if project:
        for line_name in project.get("shudao_lines") or []:
            for line_id in graph.by_name.get(normalize_name(line_name), []):
                if graph.nodes[line_id].get("node_type") == "蜀道线路":
                    relations.append(
                        {
                            "edge_id": f"syn_{node_id}_{line_id}_分布于",
                            "relation": "分布于",
                            "relation_class": "fact",
                            "direction": "out",
                            "other_id": line_id,
                            "other_name": line_name,
                            "other_type": "蜀道线路",
                            "source_url": "",
                            "evidence": "线路归属",
                        }
                    )
    payload["relations"] = relations[:80]
    return payload


def neighbors(graph: GraphIndex, node_id: str, depth: int = 1, limit: int = 60) -> dict[str, Any]:
    if node_id not in graph.nodes:
        return {"nodes": [], "edges": []}
    depth = max(1, min(depth, 2))
    limit = max(1, min(limit, 200))
    seen = {node_id}
    queue: deque[tuple[str, int]] = deque([(node_id, 0)])
    collected = []
    while queue and len(seen) < limit:
        current, level = queue.popleft()
        if level >= depth:
            continue
        for edge in graph.out_edges.get(current, []) + graph.in_edges.get(current, []):
            other = edge.to_id if edge.from_id == current else edge.from_id
            collected.append(edge)
            if other not in seen and len(seen) < limit:
                seen.add(other)
                queue.append((other, level + 1))
    nodes = [_node_payload(graph.nodes[item], 10) for item in seen]
    edges = [_edge_payload(edge) for edge in collected if edge.from_id in seen and edge.to_id in seen]
    unique = {edge["id"]: edge for edge in edges}
    return {"nodes": nodes, "edges": list(unique.values())}


def search(graph: GraphIndex, query: str, limit: int = 20) -> list[dict[str, Any]]:
    query = normalize_name(query)
    if not query:
        return []
    scored = []
    for node_id, node in graph.nodes.items():
        name = normalize_name(node.get("name"))
        if not name:
            continue
        if name == query:
            score = 0
        elif name.startswith(query):
            score = 1
        elif query in name:
            score = 2
        else:
            continue
        scored.append((score, len(name), node))
    scored.sort(
        key=lambda item: (
            item[0],
            _TYPE_ORDER.get(item[2].get("node_type", ""), 9),
            item[1],
            item[2].get("node_id", ""),
        )
    )
    return [_node_payload(node, 10) for _, _, node in scored[:limit]]


def shortest_path(graph: GraphIndex, source: str, target: str, max_depth: int = 6) -> dict[str, Any]:
    if source not in graph.nodes or target not in graph.nodes:
        return {"nodes": [], "edges": []}
    queue: deque[tuple[str, int]] = deque([(source, 0)])
    parent: dict[str, tuple[str, Any]] = {}
    seen = {source}
    while queue:
        current, level = queue.popleft()
        if current == target:
            break
        if level >= max_depth:
            continue
        for edge in graph.out_edges.get(current, []) + graph.in_edges.get(current, []):
            other = edge.to_id if edge.from_id == current else edge.from_id
            if other in seen:
                continue
            seen.add(other)
            parent[other] = (current, edge)
            queue.append((other, level + 1))
    if target not in seen:
        return {"nodes": [], "edges": []}
    path_nodes = [target]
    path_edges = []
    current = target
    while current != source:
        previous, edge = parent[current]
        path_edges.append(edge)
        path_nodes.append(previous)
        current = previous
    path_nodes.reverse()
    path_edges.reverse()
    return {
        "nodes": [_node_payload(graph.nodes[item], 12) for item in path_nodes],
        "edges": [_edge_payload(edge) for edge in path_edges],
    }


def stats(graph: GraphIndex) -> dict[str, Any]:
    level_counts = Counter(
        project.get("level") for project in graph.projects.values() if project.get("level")
    )
    type_counts = Counter(node.get("node_type") for node in graph.nodes.values())
    return {
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "projects": len(graph.projects),
        "corridor_projects": sum(1 for project in graph.projects.values() if project.get("shudao_lines")),
        "items": len(graph.items),
        "inheritors": len(graph.inheritors),
        "line_nodes": len(graph.line_nodes),
        "cities": len({_project_city(project) for project in graph.projects.values() if _project_city(project)}),
        "levels": dict(level_counts),
        "types": dict(type_counts),
    }
