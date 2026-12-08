"""图谱导入层测试：节点/边导出、事实与候选关系、可回溯抽样。"""

from __future__ import annotations

import csv
import json

from ichkg.config import Settings
from ichkg.kg.graph import build_graph, validate_graph, write_graph


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _fixture(tmp_path):
    clean = tmp_path / "processed" / "clean"
    projects = [
        {
            "entity_id": "proj_nat_a",
            "name": "剑门关传说",
            "name_norm": "剑门关传说",
            "category": "民间文学",
            "level": "国家级",
            "code": "Ⅰ-1",
            "batch": "第一批",
            "batch_year": "2006",
            "regions": [{"raw": "四川省广元市剑阁县", "province": "四川省", "city": "广元市", "county": "剑阁县"}],
            "source_quality": "official",
            "confidence": "high",
            "latitude": 32.2,
            "longitude": 105.5,
            "shudao_lines": ["金牛道"],
            "shudao_scope": "county",
            "hierarchy_status": "national",
        },
        {
            "entity_id": "proj_sc_b",
            "name": "剑门豆腐制作技艺",
            "name_norm": "剑门豆腐制作技艺",
            "category": "传统技艺",
            "level": "省级",
            "batch": "第七批",
            "batch_year": "2021",
            "regions": [{"raw": "四川省广元市剑阁县", "province": "四川省", "city": "广元市", "county": "剑阁县"}],
            "source_quality": "official",
            "confidence": "high",
            "latitude": 32.2,
            "longitude": 105.5,
            "shudao_lines": ["金牛道"],
            "shudao_scope": "city",
            "hierarchy_status": "local_only",
        },
    ]
    items = [
        {
            "entity_id": "item_nat_a1",
            "project_id": "proj_nat_a",
            "name": "剑门关传说",
            "name_norm": "剑门关传说",
            "category": "民间文学",
            "level": "国家级",
            "batch": "第一批",
            "batch_year": "2006",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "protection_unit": "剑阁县文化馆",
            "content": "剑门关传说正文",
            "source_quality": "official",
            "content_url": "https://example.gov.cn/a",
            "shudao_lines": ["金牛道"],
            "shudao_scope": "county",
            "region_source": "ihchina",
        },
        {
            "entity_id": "item_sc_b1",
            "project_id": "proj_sc_b",
            "name": "剑门豆腐制作技艺",
            "name_norm": "剑门豆腐制作技艺",
            "category": "传统技艺",
            "level": "省级",
            "batch": "第七批",
            "batch_year": "2021",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "protection_unit": "剑阁县文化馆",
            "content": "",
            "source_quality": "official",
            "shudao_lines": ["金牛道"],
            "shudao_scope": "city",
            "region_source": "protection_unit",
        },
    ]
    inheritors = [
        {
            "entity_id": "inh_1",
            "name": "张三",
            "name_norm": "张三",
            "project_id": "proj_nat_a",
            "project_name": "剑门关传说",
            "category": "民间文学",
            "level": "国家级",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "region_confidence": "high",
        }
    ]
    alignments = [
        {
            "from_entity": "proj_sc_b",
            "to_entity": "proj_nat_a",
            "relation": "same_as",
            "level": "exact",
            "confidence": 0.9,
            "evidence": "name_match",
        },
        {
            "from_entity": "proj_sc_b",
            "to_entity": "proj_nat_a",
            "relation": "candidate_same_as",
            "level": "fuzzy",
            "confidence": 0.72,
            "evidence": "alias_match",
        },
        {
            "from_entity": "openkg:project:Ⅰ-1",
            "to_entity": "proj_nat_a",
            "relation": "same_as",
            "level": "exact",
            "confidence": 1.0,
            "evidence": "openkg",
        },
    ]
    nodes = [
        {
            "entity_id": "node_a",
            "name": "剑门关",
            "node_type": "关隘",
            "line": "金牛道",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "seq": 1,
            "latitude": 32.22,
            "longitude": 105.56,
            "source_url": "https://example.gov.cn/node",
            "evidence": "剑门关为金牛道咽喉",
            "confidence": "high",
        },
        {
            "entity_id": "node_b",
            "name": "翠云廊",
            "node_type": "古柏群",
            "line": "金牛道",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "seq": 2,
            "latitude": 32.20,
            "longitude": 105.55,
            "source_url": "https://example.gov.cn/node2",
            "evidence": "翠云廊古柏群",
            "confidence": "high",
        },
    ]
    segments = [
        {
            "entity_id": "seg_1",
            "line": "金牛道",
            "from_node": "node_a",
            "to_node": "node_b",
            "seq": 1,
            "length_km": 3.1,
        }
    ]
    links = [
        {
            "entity_id": "link_1",
            "project_item": "item_nat_a1",
            "node": "node_a",
            "line": "金牛道",
            "relation": "same_area",
            "match_level": "city",
            "distance_km": 12.3,
            "confidence": "low",
            "evidence": "同市相距 12.3 km",
        }
    ]
    _write(clean / "projects.jsonl", projects)
    _write(clean / "project_items.jsonl", items)
    _write(clean / "inheritors.jsonl", inheritors)
    _write(clean / "alignments.jsonl", alignments)
    _write(clean / "line_nodes.jsonl", nodes)
    _write(clean / "line_segments.jsonl", segments)
    _write(clean / "project_node_links.jsonl", links)
    return tmp_path / "processed"


def test_build_graph_nodes_and_edges(tmp_path):
    processed = _fixture(tmp_path)
    graph = build_graph(processed)
    node_ids = {node["node_id"] for node in graph["nodes"]}
    assert len(node_ids) == len(graph["nodes"])
    assert "proj_nat_a" in node_ids
    assert "node_a" in node_ids
    assert "root_tianfu" in node_ids

    relations = {edge["relation"] for edge in graph["edges"]}
    for relation in ("包含", "属于", "公布于", "位于", "传承", "掌握", "分布于", "保护", "相邻", "邻近", "同义于", "候选同义"):
        assert relation in relations

    # 所有边的端点都存在于节点表
    assert all(edge["from_id"] in node_ids and edge["to_id"] in node_ids for edge in graph["edges"])


def test_build_graph_marks_candidates(tmp_path):
    graph = build_graph(_fixture(tmp_path))
    candidates = [edge for edge in graph["edges"] if edge["relation_class"] == "candidate"]
    facts = [edge for edge in graph["edges"] if edge["relation_class"] == "fact"]
    assert facts and candidates
    # 市域兜底线路与同市邻近关系应为候选
    assert any(edge["relation"] == "分布于" and edge["from_id"] == "proj_sc_b" for edge in candidates)
    assert any(edge["relation"] == "邻近" for edge in candidates)
    assert any(edge["relation"] == "候选同义" for edge in candidates)


def test_build_graph_carries_openkg_id_and_region_hierarchy(tmp_path):
    graph = build_graph(_fixture(tmp_path))
    projects = {node["node_id"]: node for node in graph["nodes"]}
    assert projects["proj_nat_a"]["openkg_id"] == "openkg:project:Ⅰ-1"
    regions = {node["full_name"] for node in graph["nodes"] if node["node_type"] == "地区"}
    assert {"四川省", "四川省/广元市", "四川省/广元市/剑阁县"} <= regions


def test_validate_graph_samples_are_traceable(tmp_path):
    processed = _fixture(tmp_path)
    graph = build_graph(processed)
    report = validate_graph(graph["nodes"], graph["edges"], processed, sample_size=20)
    assert report["orphan_edges"] == 0
    assert report["duplicate_node_ids"] == 0
    assert report["traceability"]["failed"] == 0
    assert report["traceability"]["sampled"] >= 1
    assert all(row["traceable"] for row in report["traceability"]["sample"])
    assert report["relation_class"]["fact"] > 0
    assert report["relation_class"]["candidate"] > 0


def test_write_graph_outputs_csv_and_report(tmp_path):
    processing_root = _fixture(tmp_path)
    settings = Settings(data_dir=tmp_path)
    report = write_graph(settings)
    out = processing_root / "graph"
    with (out / "nodes.csv").open(encoding="utf-8") as fh:
        node_rows = list(csv.DictReader(fh))
    with (out / "edges.csv").open(encoding="utf-8") as fh:
        edge_rows = list(csv.DictReader(fh))
    assert len(node_rows) == report["nodes"]
    assert len(edge_rows) == report["edges"]
    assert {"node_id", "node_type", "name"} <= set(node_rows[0])
    assert {"edge_id", "from_id", "to_id", "relation", "relation_class"} <= set(edge_rows[0])
    assert (out / "graph_report.json").exists()
