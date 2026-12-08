"""RAG 流水线测试：双路检索、证据引用、自检拒答与评测报告。"""

from __future__ import annotations

import csv
import json

from ichkg.config import Settings
from ichkg.rag.pipeline import RagPipeline, evaluate


def _write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def _fixture(tmp_path):
    clean = tmp_path / "processed" / "clean"
    graph = tmp_path / "processed" / "graph"

    projects = [
        {
            "entity_id": "proj_nat_a",
            "name": "剑门关传说",
            "category": "民间文学",
            "level": "国家级",
            "batch": "第一批",
            "batch_year": "2006",
            "regions": [{"raw": "四川省广元市剑阁县", "province": "四川省", "city": "广元市", "county": "剑阁县"}],
            "shudao_lines": ["金牛道"],
            "hierarchy_status": "national",
        },
        {
            "entity_id": "proj_nat_b",
            "name": "剑门豆腐制作技艺",
            "category": "传统技艺",
            "level": "国家级",
            "batch": "第二批",
            "batch_year": "2008",
            "regions": [{"raw": "四川省广元市剑阁县", "province": "四川省", "city": "广元市", "county": "剑阁县"}],
            "shudao_lines": ["金牛道"],
            "hierarchy_status": "national",
        },
    ]
    items = [
        {
            "entity_id": "item_nat_a1",
            "project_id": "proj_nat_a",
            "name": "剑门关传说",
            "level": "国家级",
            "category": "民间文学",
            "batch": "第一批",
            "batch_year": "2006",
            "region_raw": "四川省广元市剑阁县",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "content": "剑门关传说讲述蜀道剑门关一带的历史故事与民间想象。",
            "content_url": "https://example.gov.cn/a",
            "shudao_lines": ["金牛道"],
        },
        {
            "entity_id": "item_nat_b1",
            "project_id": "proj_nat_b",
            "name": "剑门豆腐制作技艺",
            "level": "国家级",
            "category": "传统技艺",
            "batch": "第二批",
            "batch_year": "2008",
            "region_raw": "四川省广元市剑阁县",
            "province": "四川省",
            "city": "广元市",
            "county": "剑阁县",
            "content": "剑门豆腐以当地黄豆和山泉水制作，质地细嫩，是剑门关特色饮食。",
            "content_url": "https://example.gov.cn/b",
            "shudao_lines": ["金牛道"],
        },
    ]
    inheritors = [
        {
            "entity_id": "inh_1",
            "name": "张三",
            "project_id": "proj_nat_a",
            "project_name": "剑门关传说",
            "province": "四川省",
            "level": "国家级",
        }
    ]
    line_nodes = [
        {
            "entity_id": "node_1",
            "name": "剑门关",
            "node_type": "关隘",
            "line": "金牛道",
            "admin": "四川省广元市剑阁县",
            "evidence": "剑门关是金牛道上的重要关隘。",
            "source_url": "https://example.gov.cn/node",
        }
    ]
    _write_jsonl(clean / "projects.jsonl", projects)
    _write_jsonl(clean / "project_items.jsonl", items)
    _write_jsonl(clean / "inheritors.jsonl", inheritors)
    _write_jsonl(clean / "line_nodes.jsonl", line_nodes)

    node_fields = [
        "node_id", "node_type", "name", "level", "category", "batch", "batch_year",
        "province", "city", "county", "source_file", "source_id", "source_url",
    ]
    nodes = [
        {"node_id": "root_tianfu", "node_type": "天府文化区域", "name": "天府文化"},
        {"node_id": "proj_nat_a", "node_type": "非遗项目", "name": "剑门关传说", "level": "国家级",
         "category": "民间文学", "batch": "第一批", "batch_year": "2006", "province": "四川省",
         "city": "广元市", "county": "剑阁县", "source_file": "projects.jsonl", "source_id": "proj_nat_a"},
        {"node_id": "proj_nat_b", "node_type": "非遗项目", "name": "剑门豆腐制作技艺", "level": "国家级",
         "category": "传统技艺", "batch": "第二批", "batch_year": "2008", "province": "四川省",
         "city": "广元市", "county": "剑阁县", "source_file": "projects.jsonl", "source_id": "proj_nat_b"},
        {"node_id": "item_nat_a1", "node_type": "子项", "name": "剑门关传说", "level": "国家级",
         "province": "四川省", "city": "广元市", "county": "剑阁县", "source_file": "project_items.jsonl",
         "source_id": "item_nat_a1", "source_url": "https://example.gov.cn/a"},
        {"node_id": "item_nat_b1", "node_type": "子项", "name": "剑门豆腐制作技艺", "level": "国家级",
         "province": "四川省", "city": "广元市", "county": "剑阁县", "source_file": "project_items.jsonl",
         "source_id": "item_nat_b1", "source_url": "https://example.gov.cn/b"},
        {"node_id": "inh_1", "node_type": "传承人", "name": "张三", "level": "国家级",
         "province": "四川省", "source_file": "inheritors.jsonl", "source_id": "inh_1"},
        {"node_id": "cat_1", "node_type": "类别", "name": "民间文学"},
        {"node_id": "line_1", "node_type": "蜀道线路", "name": "金牛道"},
        {"node_id": "node_1", "node_type": "线路节点", "name": "剑门关", "province": "四川省",
         "city": "广元市", "county": "剑阁县", "source_file": "line_nodes.jsonl",
         "source_id": "node_1", "source_url": "https://example.gov.cn/node"},
    ]
    _write_csv(graph / "nodes.csv", nodes, node_fields)

    edge_fields = [
        "edge_id", "from_id", "to_id", "relation", "relation_class", "source_file",
        "source_field", "source_id", "source_url", "evidence", "line", "distance_km",
    ]
    edges = [
        {"edge_id": "e0", "from_id": "line_1", "to_id": "node_1", "relation": "包含",
         "relation_class": "fact", "source_file": "line_nodes.jsonl", "source_field": "line",
         "source_id": "node_1", "evidence": "金牛道包含剑门关"},
        {"edge_id": "e1", "from_id": "proj_nat_a", "to_id": "item_nat_a1", "relation": "包含",
         "relation_class": "fact", "source_file": "project_items.jsonl", "source_field": "project_id",
         "source_id": "item_nat_a1", "evidence": "项目包含子项"},
        {"edge_id": "e2", "from_id": "proj_nat_b", "to_id": "item_nat_b1", "relation": "包含",
         "relation_class": "fact", "source_file": "project_items.jsonl", "source_field": "project_id",
         "source_id": "item_nat_b1", "evidence": "项目包含子项"},
        {"edge_id": "e3", "from_id": "proj_nat_a", "to_id": "cat_1", "relation": "属于",
         "relation_class": "fact", "source_file": "projects.jsonl", "source_field": "category",
         "source_id": "proj_nat_a", "evidence": "民间文学"},
        {"edge_id": "e4", "from_id": "inh_1", "to_id": "proj_nat_a", "relation": "传承",
         "relation_class": "fact", "source_file": "inheritors.jsonl", "source_field": "project_id",
         "source_id": "inh_1", "evidence": "张三传承剑门关传说"},
        {"edge_id": "e5", "from_id": "item_nat_a1", "to_id": "line_1", "relation": "分布于",
         "relation_class": "fact", "source_file": "project_items.jsonl", "source_field": "shudao_lines",
         "source_id": "item_nat_a1", "evidence": "金牛道", "line": "金牛道"},
        {"edge_id": "e6", "from_id": "item_nat_b1", "to_id": "line_1", "relation": "分布于",
         "relation_class": "fact", "source_file": "project_items.jsonl", "source_field": "shudao_lines",
         "source_id": "item_nat_b1", "evidence": "金牛道", "line": "金牛道"},
    ]
    _write_csv(graph / "edges.csv", edges, edge_fields)

    return Settings(data_dir=tmp_path)


def test_project_facts_with_citations(tmp_path):
    pipeline = RagPipeline(_fixture(tmp_path))

    answer = pipeline.answer("《剑门关传说》属于哪一类非物质文化遗产？")
    assert answer.answer == "民间文学"
    assert answer.citations
    assert "proj_nat_a" in answer.evidence_entities
    assert answer.verified and not answer.refused

    batch = pipeline.answer("《剑门关传说》是第几批国家级非物质文化遗产代表性项目？")
    assert batch.answer == "第一批"

    year = pipeline.answer("《剑门关传说》是哪一年公布的非物质文化遗产项目？")
    assert year.answer == "2006"

    region = pipeline.answer("《剑门关传说》的申报地区或单位是哪里？")
    assert region.answer == "四川省广元市剑阁县"

    line = pipeline.answer("非遗项目《剑门关传说》属于蜀道哪条线路？")
    assert line.answer == "金牛道"


def test_inheritor_and_aggregate_questions(tmp_path):
    pipeline = RagPipeline(_fixture(tmp_path))

    people = pipeline.answer("哪些国家级代表性传承人与《剑门关传说》相关？")
    assert people.answer == "张三"
    assert "inh_1" in people.evidence_entities

    project = pipeline.answer("传承人张三（四川省）的代表性项目是什么？")
    assert project.answer == "剑门关传说"
    assert "inh_1" in project.evidence_entities

    count = pipeline.answer("四川省广元市共有多少项国家级非物质文化遗产代表性项目？")
    assert count.answer == "2"
    assert {"proj_nat_a", "proj_nat_b"} <= set(count.evidence_entities)

    comparison = pipeline.answer("《剑门关传说》和《剑门豆腐制作技艺》哪一个公布年份更早？")
    assert comparison.answer == "剑门关传说"


def test_open_question_returns_text_citation(tmp_path):
    pipeline = RagPipeline(_fixture(tmp_path))
    answer = pipeline.answer("剑门豆腐的制作特点是什么？")
    assert not answer.refused
    assert answer.answer.startswith("根据公开资料")
    assert answer.citations
    assert answer.citations[0].kind == "text"
    assert answer.citations[0].source_url.startswith("https://example.gov.cn")


def test_unanswerable_question_is_refused(tmp_path):
    pipeline = RagPipeline(_fixture(tmp_path))
    answer = pipeline.answer("月球上的非物质文化遗产项目有哪些？")
    assert answer.refused
    assert answer.citations == []
    assert "证据不足" in answer.answer


def test_evaluate_writes_report(tmp_path, monkeypatch):
    import ichkg.rag.pipeline as module

    settings = _fixture(tmp_path)
    questions = [
        {
            "id": "q1",
            "question": "《剑门关传说》属于哪一类非物质文化遗产？",
            "answer": "民间文学",
            "question_type": "project_category",
            "evidence": ["proj_nat_a"],
        },
        {
            "id": "q2",
            "question": "《剑门关传说》和《剑门豆腐制作技艺》哪一个公布年份更早？",
            "answer": "剑门关传说",
            "question_type": "comparison_year",
            "evidence": ["proj_nat_a", "proj_nat_b"],
        },
    ]
    questions_path = tmp_path / "questions.jsonl"
    _write_jsonl(questions_path, questions)
    monkeypatch.setattr(module, "QUESTIONS_PATH", questions_path)

    output = tmp_path / "out"
    report = evaluate(settings, output_dir=output)
    assert report["total"] == 2
    assert report["answer_accuracy"] == 1.0
    assert report["citation_rate"] == 1.0
    assert report["entity_grounding_rate"] == 1.0
    assert report["acceptance"]["pass"]
    assert (output / "answers.jsonl").exists()
    assert json.loads((output / "report.json").read_text(encoding="utf-8"))["total"] == 2
