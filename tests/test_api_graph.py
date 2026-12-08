"""图谱浏览 API 纯函数测试。"""

from __future__ import annotations

from ichkg.api import graph as graph_api
from ichkg.rag.index import GraphIndex

from test_rag import _fixture


def test_stats_and_overview(tmp_path):
    settings = _fixture(tmp_path)
    graph = GraphIndex(settings)

    stats = graph_api.stats(graph)
    assert stats["projects"] == 2
    assert stats["corridor_projects"] == 2
    assert stats["items"] == 2
    assert stats["line_nodes"] == 1

    line_view = graph_api.overview(graph, "line")
    ids = {node["id"] for node in line_view["nodes"]}
    assert {"root_tianfu", "line_1", "node_1"} <= ids
    assert any(edge["source"] == "root_tianfu" and edge["target"] == "line_1" for edge in line_view["edges"])

    project_view = graph_api.overview(graph, "project")
    project_ids = {node["id"] for node in project_view["nodes"]}
    assert {"proj_nat_a", "proj_nat_b"} <= project_ids
    assert any(edge["relation"] == "分布于" for edge in project_view["edges"])

    region_view = graph_api.overview(graph, "region")
    city = next(node for node in region_view["nodes"] if node["type"] == "地区")
    assert city["label"] == "广元市"
    assert any(edge["target"] == city["id"] for edge in region_view["edges"])


def test_node_detail_and_neighbors(tmp_path):
    graph = GraphIndex(_fixture(tmp_path))

    detail = graph_api.node_detail(graph, "proj_nat_a")
    assert detail is not None
    assert detail["label"] == "剑门关传说"
    assert detail["attributes"]["item_count"] == 1
    assert detail["attributes"]["inheritor_count"] == 1
    relations = {(item["relation"], item["other_id"]) for item in detail["relations"]}
    assert ("包含", "item_nat_a1") in relations
    assert ("传承", "inh_1") in relations
    assert ("分布于", "line_1") in relations

    neighbours = graph_api.neighbors(graph, "proj_nat_a", depth=1, limit=20)
    neighbour_ids = {node["id"] for node in neighbours["nodes"]}
    assert {"proj_nat_a", "item_nat_a1", "inh_1"} <= neighbour_ids


def test_search_and_path(tmp_path):
    graph = GraphIndex(_fixture(tmp_path))

    results = graph_api.search(graph, "剑门豆腐")
    assert results
    assert results[0]["id"] == "proj_nat_b"

    path = graph_api.shortest_path(graph, "proj_nat_a", "line_1")
    assert [node["id"] for node in path["nodes"]] == ["proj_nat_a", "item_nat_a1", "line_1"]
    assert len(path["edges"]) == 2
