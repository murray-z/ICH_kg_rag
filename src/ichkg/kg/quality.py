"""数据质量报告：基于清洗产物计算完整性、唯一性、一致性与覆盖度指标。"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from ..config import ROOT, Settings
from ..models import utcnow
from ..normalize.category import CANONICAL_CATEGORIES, normalize_category
from .entities import Alignment, InheritorEntity, ProjectEntity, ProjectItemEntity


def alignment_kind(entity_id: str) -> str:
    if entity_id.startswith("openkg:"):
        return "openkg"
    if entity_id.startswith("proj_nat_"):
        return "national"
    if entity_id.startswith("proj_sc_"):
        return "provincial"
    if entity_id.startswith("proj_gy_") or entity_id.startswith("proj_hz_"):
        return "municipal"
    if entity_id.startswith("inh_"):
        return "inheritor"
    return "other"


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _load(path: Path, model: type) -> list[Any]:
    if not path.exists():
        return []
    return [
        model.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _missing(rows: list[Any], fields: tuple[str, ...]) -> int:
    return sum(
        1
        for row in rows
        if any(not str(getattr(row, field, "") or "").strip() for field in fields)
    )


def _year_range(rows: list[Any]) -> dict[str, int]:
    years = [
        int(str(row.batch_year))
        for row in rows
        if str(getattr(row, "batch_year", "") or "").isdigit()
    ]
    return {"min": min(years), "max": max(years)} if years else {}


def _evaluation_metrics() -> dict[str, Any]:
    path = ROOT / "eval" / "questions" / "questions.jsonl"
    if not path.exists():
        return {"questions": 0, "types": {}, "path": str(path.relative_to(ROOT))}
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return {
        "questions": len(rows),
        "types": dict(sorted(Counter(row.get("question_type", "") for row in rows).items())),
        "path": str(path.relative_to(ROOT)),
    }


def collect_quality_metrics(settings: Settings) -> dict[str, Any]:
    """从 ``data/processed/clean`` 读取产物并计算质量指标。"""
    clean_dir = settings.processed_dir / "clean"
    projects = _load(clean_dir / "projects.jsonl", ProjectEntity)
    items = _load(clean_dir / "project_items.jsonl", ProjectItemEntity)
    inheritors = _load(clean_dir / "inheritors.jsonl", InheritorEntity)
    alignments = _load(clean_dir / "alignments.jsonl", Alignment)

    report_path = clean_dir / "clean_report.json"
    clean_report = (
        json.loads(report_path.read_text(encoding="utf-8"))
        if report_path.exists()
        else {}
    )
    integrity = clean_report.get("integrity", {})
    duplicates = clean_report.get("duplicates", {})
    line_graph = clean_report.get("line_graph", {})

    national_items = [item for item in items if item.level == "国家级"]
    secondary_items = [item for item in items if item.source_quality == "secondary"]
    items_with_coord = [
        item for item in items if item.latitude is not None and item.longitude is not None
    ]
    coord_levels = Counter(item.coord_level for item in items_with_coord if item.coord_level)
    shudao_items = [item for item in items if item.shudao_lines]
    shudao_projects = sum(1 for project in projects if project.shudao_lines)
    shudao_line_counts = Counter(line for item in shudao_items for line in item.shudao_lines)
    shudao_scope_counts = Counter(
        item.shudao_scope or "unknown" for item in shudao_items
    )
    shudao_content_items = [item for item in shudao_items if item.content.strip()]
    shudao_content_sources = Counter(
        item.content_source or "unknown" for item in shudao_content_items
    )
    shudao_content_levels = Counter(item.level for item in shudao_content_items)
    shudao_content_by_line = Counter(
        line for item in shudao_content_items for line in item.shudao_lines
    )
    evaluation = _evaluation_metrics()

    project_missing = _missing(
        projects, ("entity_id", "name", "name_norm", "category", "level")
    )
    item_missing = _missing(
        items,
        ("entity_id", "project_id", "name", "name_norm", "category", "level", "source_id"),
    )
    inheritor_missing = _missing(
        inheritors, ("entity_id", "name", "name_norm")
    )
    content_ok = sum(1 for item in national_items if item.content.strip())
    item_region_ok = sum(
        1
        for item in items
        if item.province or item.city or item.county or item.town or item.protection_unit
    )
    inheritor_region_ok = sum(
        1 for inheritor in inheritors if inheritor.province or inheritor.city or inheritor.county
    )
    provenance_ok = sum(
        1
        for item in secondary_items
        if item.source_url and item.evidence and item.confidence
        and item.source_quality == "secondary"
    )

    category_labels = Counter(
        (item.category_raw or item.category) for item in items if item.category or item.category_raw
    )
    category_normalized = Counter(
        normalize_category(item.category) for item in items if item.category
    )
    category_variants = {
        label: normalize_category(label)
        for label in category_labels
        if normalize_category(label) != label
    }
    stored_nonstandard = [
        item for item in items if item.category and normalize_category(item.category) != item.category
    ]
    category_canonical_items = sum(
        count
        for label, count in category_normalized.items()
        if label in CANONICAL_CATEGORIES
    )

    item_quality = Counter(item.source_quality or "official" for item in items)
    project_quality = Counter(project.source_quality or "official" for project in projects)
    item_confidence = Counter(item.confidence or "high" for item in items)
    verify_items = sum(1 for item in items if item.verify)

    alignment_confidences = [alignment.confidence for alignment in alignments]
    alignment_pairs = Counter(
        (alignment_kind(alignment.from_entity), alignment_kind(alignment.to_entity))
        for alignment in alignments
    )
    project_counts = Counter(project.level for project in projects)
    national_aligned = alignment_pairs[("openkg", "national")]
    provincial_aligned = alignment_pairs[("provincial", "national")]
    municipal_aligned = sum(
        count
        for (source, target), count in alignment_pairs.items()
        if source == "municipal" and target in {"provincial", "national"}
    )
    inheritor_aligned = alignment_pairs[("openkg", "inheritor")]

    source_counter: Counter[str] = Counter()
    for project in projects:
        for source in project.sources:
            source_counter[source] += 1

    completeness = {
        "project_required_rate": _rate(len(projects) - project_missing, len(projects)),
        "item_required_rate": _rate(len(items) - item_missing, len(items)),
        "inheritor_required_rate": _rate(
            len(inheritors) - inheritor_missing, len(inheritors)
        ),
        "national_content_coverage": _rate(content_ok, len(national_items)),
        "item_region_coverage": _rate(item_region_ok, len(items)),
        "inheritor_region_coverage": _rate(inheritor_region_ok, len(inheritors)),
        "inheritor_region_missing": len(inheritors) - inheritor_region_ok,
        "inheritor_region_sources": dict(
            sorted(Counter(item.region_source or "unknown" for item in inheritors).items())
        ),
        "batch_coverage": _rate(
            sum(1 for project in projects if project.batch), len(projects)
        ),
        "batch_year_coverage": _rate(
            sum(1 for project in projects if project.batch_year), len(projects)
        ),
        "secondary_provenance_coverage": _rate(provenance_ok, len(secondary_items)),
        "corridor_content_coverage": _rate(
            len(shudao_content_items), len(shudao_items)
        ),
    }

    uniqueness = {
        "project_entity_id_duplicates": integrity.get("primary_keys", {}).get(
            "project_entity_id_duplicates", 0
        ),
        "item_entity_id_duplicates": integrity.get("primary_keys", {}).get(
            "item_entity_id_duplicates", 0
        ),
        "inheritor_entity_id_duplicates": integrity.get("primary_keys", {}).get(
            "inheritor_entity_id_duplicates", 0
        ),
        "regional_project_name_category_duplicates": integrity.get(
            "primary_keys", {}
        ).get("regional_project_name_category_duplicates", 0),
        "alignment_pair_duplicates": integrity.get("primary_keys", {}).get(
            "alignment_pair_duplicates", 0
        ),
        "national_same_name_groups": duplicates.get("ihchina_project_same_name_groups", 0),
        "inheritor_same_name_groups": duplicates.get(
            "ihchina_inheritor_same_name_groups", 0
        ),
    }

    consistency = {
        **integrity.get("referential", {}),
        "category_labels": len(category_labels),
        "canonical_category_labels": len(CANONICAL_CATEGORIES),
        "category_variants": len(category_variants),
        "category_canonical_coverage": _rate(
            category_canonical_items, sum(category_labels.values())
        ),
        "category_variant_examples": category_variants,
    }

    accuracy = {
        "item_source_quality": dict(sorted(item_quality.items())),
        "project_source_quality": dict(sorted(project_quality.items())),
        "item_confidence": dict(sorted(item_confidence.items())),
        "verify_items": verify_items,
        "secondary_not_public_items": sum(
            1 for item in secondary_items if item.verification_status == "not_public"
        ),
        "secondary_verification_status": dict(
            sorted(
                Counter(
                    item.verification_status or "unset" for item in secondary_items
                ).items()
            )
        ),
        "secondary_item_ratio": _rate(len(secondary_items), len(items)),
        "alignment_confidence_min": round(min(alignment_confidences), 4)
        if alignment_confidences
        else 0.0,
        "alignment_confidence_max": round(max(alignment_confidences), 4)
        if alignment_confidences
        else 0.0,
        "alignment_confidence_mean": round(
            statistics.fmean(alignment_confidences), 4
        )
        if alignment_confidences
        else 0.0,
        "alignment_confidence_distribution": {
            f"{value:.2f}": count
            for value, count in sorted(Counter(round(c, 2) for c in alignment_confidences).items())
        },
        "alignment_evidence_coverage": _rate(
            sum(1 for alignment in alignments if alignment.evidence), len(alignments)
        ),
    }

    coverage = {
        "batch_coverage": integrity.get("batch_coverage", {}),
        "sources": dict(sorted(source_counter.items())),
        "alignment_pairs": {
            f"{source}->{target}": count
            for (source, target), count in sorted(alignment_pairs.items())
        },
        "alignment_coverage": {
            "national_to_openkg": _rate(
                national_aligned, project_counts.get("国家级", 0)
            ),
            "provincial_to_national": _rate(
                provincial_aligned, project_counts.get("省级", 0)
            ),
            "municipal_to_upper": _rate(
                municipal_aligned, project_counts.get("市级", 0)
            ),
            "inheritor_to_openkg": _rate(inheritor_aligned, len(inheritors)),
        },
        "year_range": {
            "projects": _year_range(projects),
            "national_items": _year_range(national_items),
            "inheritors": _year_range(inheritors),
        },
        "coordinate_fields": bool(items_with_coord),
        "coordinate_coverage": _rate(len(items_with_coord), len(items)),
        "coordinate_levels": dict(sorted(coord_levels.items())),
        "shudao_items": len(shudao_items),
        "shudao_projects": shudao_projects,
        "shudao_line_distribution": dict(sorted(shudao_line_counts.items())),
        "shudao_scope_distribution": dict(sorted(shudao_scope_counts.items())),
        "shudao_content_items": len(shudao_content_items),
        "shudao_content_coverage": _rate(
            len(shudao_content_items), len(shudao_items)
        ),
        "shudao_content_sources": dict(sorted(shudao_content_sources.items())),
        "shudao_content_levels": dict(sorted(shudao_content_levels.items())),
        "shudao_content_by_line": dict(sorted(shudao_content_by_line.items())),
        "line_nodes": line_graph.get("nodes", 0),
        "line_segments": line_graph.get("segments", 0),
        "project_node_links": line_graph.get("project_links", 0),
        "line_nodes_per_line": line_graph.get("nodes_per_line", {}),
        "line_nodes_per_type": line_graph.get("nodes_per_type", {}),
        "hierarchy_status": dict(
            sorted(
                Counter(
                    f"{project.level}:{project.hierarchy_status or 'unknown'}"
                    for project in projects
                ).items()
            )
        ),
        "candidate_alignments": sum(
            1 for alignment in alignments if alignment.relation == "candidate_same_as"
        ),
    }

    errors = list(integrity.get("errors", []))
    warnings = list(integrity.get("warnings", []))
    inheritor_missing_region = len(inheritors) - inheritor_region_ok
    if completeness["inheritor_region_coverage"] < 0.98:
        warnings.append(f"{inheritor_missing_region} 位传承人缺少地区字段")
    if stored_nonstandard:
        warnings.append(
            f"仍有 {len(stored_nonstandard)} 条记录的类别未归一，需检查入库逻辑"
        )
    unverified_items = [
        item
        for item in secondary_items
        if item.verification_status in {"", "unverified"}
    ]
    if unverified_items:
        warnings.append(
            f"{len(unverified_items)} 条二手子项尚无核验证据，建议抽样复核"
        )
    coordinate_coverage = coverage["coordinate_coverage"]
    if not items_with_coord:
        warnings.append("数据不含经纬度字段，暂不能支撑蜀道线性遗产空间建模")
    elif coordinate_coverage < 0.8:
        warnings.append(
            f"子项经纬度覆盖率为 {_pct(coordinate_coverage)}，部分项目仅有省级/市级近似坐标"
        )
    if evaluation["questions"] == 0:
        warnings.append("尚未构建问答评测集，RAG 效果暂无法量化评估")
    elif evaluation["questions"] < 300:
        warnings.append(
            f"问答评测集仅 {evaluation['questions']} 题，低于 300 题的建议规模"
        )
    if shudao_items and coverage["shudao_content_coverage"] < 0.5:
        warnings.append(
            f"蜀道走廊子项正文覆盖率为 {_pct(coverage['shudao_content_coverage'])}，"
            "RAG 检索语料仍偏薄"
        )

    status = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "generated_at": utcnow(),
        "dataset": {
            "projects": len(projects),
            "items": len(items),
            "inheritors": len(inheritors),
            "alignments": len(alignments),
        },
        "completeness": completeness,
        "uniqueness": uniqueness,
        "consistency": consistency,
        "accuracy": accuracy,
        "coverage": coverage,
        "evaluation": evaluation,
        "issues": {"errors": errors, "warnings": warnings},
        "overall": {"status": status},
    }


def _check(ok: bool, detail: str) -> str:
    return f"通过（{detail}）" if ok else f"需关注（{detail}）"


def _counts_text(mapping: dict[str, Any]) -> str:
    """把计数映射渲染成易读文本，例如 official 4725、secondary 125。"""
    if not mapping:
        return "无"
    return "、".join(f"{key} {value}" for key, value in mapping.items())


def render_markdown(metrics: dict[str, Any]) -> str:
    dataset = metrics["dataset"]
    completeness = metrics["completeness"]
    uniqueness = metrics["uniqueness"]
    consistency = metrics["consistency"]
    accuracy = metrics["accuracy"]
    coverage = metrics["coverage"]
    issues = metrics["issues"]
    status_label = {"pass": "通过", "warn": "通过（有警告）", "fail": "不通过"}[
        metrics["overall"]["status"]
    ]

    lines = [
        "# 蜀道非遗知识图谱数据质量报告",
        "",
        f"- 生成时间：{metrics['generated_at']}",
        "- 数据目录：`data/processed/clean/`",
        f"- 总体结论：**{status_label}**",
        "",
        "## 1. 数据规模",
        "",
        "| 实体 | 数量 |",
        "|---|---:|",
        f"| 主项目 | {dataset['projects']} |",
        f"| 子项 | {dataset['items']} |",
        f"| 传承人 | {dataset['inheritors']} |",
        f"| 对齐关系 | {dataset['alignments']} |",
        "",
        "## 2. 完整性",
        "",
        "| 指标 | 结果 | 状态 |",
        "|---|---:|---|",
        f"| 主项目必填字段完整率 | {_pct(completeness['project_required_rate'])} | {_check(completeness['project_required_rate'] == 1.0, '必填字段')} |",
        f"| 子项必填字段完整率 | {_pct(completeness['item_required_rate'])} | {_check(completeness['item_required_rate'] == 1.0, '必填字段')} |",
        f"| 传承人必填字段完整率 | {_pct(completeness['inheritor_required_rate'])} | {_check(completeness['inheritor_required_rate'] == 1.0, '必填字段')} |",
        f"| 国家级项目正文覆盖 | {_pct(completeness['national_content_coverage'])} | {_check(completeness['national_content_coverage'] == 1.0, '正文')} |",
        f"| 子项地区/保护单位覆盖 | {_pct(completeness['item_region_coverage'])} | {_check(completeness['item_region_coverage'] == 1.0, '地区')} |",
        f"| 子项坐标覆盖 | {_pct(coverage['coordinate_coverage'])} | {_check(coverage['coordinate_coverage'] >= 0.8, '坐标')} |",
        f"| 传承人地区覆盖 | {_pct(completeness['inheritor_region_coverage'])} | {_check(completeness['inheritor_region_coverage'] >= 0.98, '地区')} |",
        f"| 项目批次覆盖 | {_pct(completeness['batch_coverage'])} | {_check(completeness['batch_coverage'] == 1.0, '批次')} |",
        f"| 项目批次年份覆盖 | {_pct(completeness['batch_year_coverage'])} | {_check(completeness['batch_year_coverage'] == 1.0, '年份')} |",
        f"| 补充层溯源字段覆盖 | {_pct(completeness['secondary_provenance_coverage'])} | {_check(completeness['secondary_provenance_coverage'] == 1.0, '溯源')} |",
        "",
        "## 3. 唯一性",
        "",
        "| 指标 | 数量 |",
        "|---|---:|",
        f"| 主项目实体 ID 重复 | {uniqueness['project_entity_id_duplicates']} |",
        f"| 子项实体 ID 重复 | {uniqueness['item_entity_id_duplicates']} |",
        f"| 传承人实体 ID 重复 | {uniqueness['inheritor_entity_id_duplicates']} |",
        f"| 省市级同名同类别项目重复 | {uniqueness['regional_project_name_category_duplicates']} |",
        f"| 对齐关系重复 | {uniqueness['alignment_pair_duplicates']} |",
        f"| 国家级同名项目组（按编号区分） | {uniqueness['national_same_name_groups']} |",
        f"| 传承人同名组 | {uniqueness['inheritor_same_name_groups']} |",
        "",
        "> 国家级同名项目按项目编号聚合，同名不代表重复；省市级按“名称 + 类别”聚合后无重复。",
        "> 传承人同名组指同名不同人（项目或地区不同），已按“姓名 + 项目 + 地区”消歧，不属于重复。",
        "",
        "## 4. 一致性",
        "",
        "| 指标 | 数量 |",
        "|---|---:|",
        f"| 子项指向不存在项目 | {consistency.get('items_with_unknown_project', 0)} |",
        f"| 传承人指向不存在项目 | {consistency.get('inheritors_with_unknown_project', 0)} |",
        f"| 对齐端点不存在 | {consistency.get('alignments_with_unknown_endpoint', 0)} |",
        f"| 项目 item_count 与子项数不一致 | {consistency.get('project_item_count_mismatch', 0)} |",
        f"| 类别标签种类 | {consistency['category_labels']} |",
        f"| 非标准类别写法 | {consistency['category_variants']} |",
        f"| 归一后落入十大门类的子项占比 | {_pct(consistency['category_canonical_coverage'])} |",
        "",
    ]
    variants = consistency.get("category_variant_examples", {})
    if variants:
        lines.extend(
            [
                "类别写法差异：",
                "",
                "| 原始标签 | 归一结果 |",
                "|---|---|",
                *[f"| {label} | {target} |" for label, target in variants.items()],
                "",
            ]
        )

    lines.extend(
        [
            "## 5. 准确性与可信度",
            "",
            "| 指标 | 结果 |",
            "|---|---|",
            f"| 子项来源质量 | {_counts_text(accuracy['item_source_quality'])} |",
            f"| 项目来源质量 | {_counts_text(accuracy['project_source_quality'])} |",
            f"| 子项置信度 | {_counts_text(accuracy['item_confidence'])} |",
            f"| 待核子项 | {accuracy['verify_items']} |",
            f"| 补充层核验状态 | {_counts_text(accuracy['secondary_verification_status'])} |",
            f"| 二手子项占比 | {_pct(accuracy['secondary_item_ratio'])} |",
            f"| 对齐置信度最小值 / 均值 / 最大值 | {accuracy['alignment_confidence_min']} / {accuracy['alignment_confidence_mean']} / {accuracy['alignment_confidence_max']} |",
            f"| 对齐证据覆盖率 | {_pct(accuracy['alignment_evidence_coverage'])} |",
            "",
            "## 6. 覆盖度与时效性",
            "",
            "| 层级/来源 | 已覆盖批次 |",
            "|---|---|",
        ]
    )
    for name, label in (
        ("national", "国家级"),
        ("provincial", "四川省级"),
        ("guangyuan", "广元市级"),
        ("hanzhong", "汉中市级"),
    ):
        block = coverage["batch_coverage"].get(name, {})
        present = "、".join(block.get("present", [])) or "无"
        lines.append(f"| {label} | {present} |")
    lines.extend(
        [
            "",
            "| 对齐方向 | 覆盖率 |",
            "|---|---:|",
            f"| 国家级项目 → OpenKG | {_pct(coverage['alignment_coverage']['national_to_openkg'])} |",
            f"| 省级项目 → 国家级 | {_pct(coverage['alignment_coverage']['provincial_to_national'])} |",
            f"| 市级项目 → 上级项目 | {_pct(coverage['alignment_coverage']['municipal_to_upper'])} |",
            f"| 传承人 → OpenKG | {_pct(coverage['alignment_coverage']['inheritor_to_openkg'])} |",
            "",
            f"- 数据源：{_counts_text(coverage['sources'])}",
            f"- 项目年份范围：{coverage['year_range']['projects']['min']}–{coverage['year_range']['projects']['max']}",
            f"- 包含经纬度字段：{'是' if coverage['coordinate_fields'] else '否'}"
            f"（子项覆盖 {_pct(coverage['coordinate_coverage'])}）",
            f"- 坐标精度分布：{_counts_text(coverage['coordinate_levels'])}",
            "- 坐标说明：坐标为公开行政区中心点，仅供空间分布参考，非项目实际点位",
            f"- 蜀道线路归属：{coverage['shudao_projects']} 个项目、{coverage['shudao_items']} 条子项",
            f"- 线路判定粒度：{_counts_text(coverage['shudao_scope_distribution'])}"
            "（county=区县精确、name_county=名称含区县、name=名称关键词、city=市域主线路）",
            f"- 线路分布：{_counts_text(coverage['shudao_line_distribution'])}",
            f"- 走廊正文覆盖：{coverage['shudao_content_items']}/{coverage['shudao_items']}"
            f"（{_pct(coverage['shudao_content_coverage'])}），"
            f"来源 {_counts_text(coverage['shudao_content_sources'])}",
            f"- 走廊正文层级：{_counts_text(coverage['shudao_content_levels'])}；"
            f"分线路 {_counts_text(coverage['shudao_content_by_line'])}",
            f"- 层级归属：{_counts_text(coverage['hierarchy_status'])}",
            f"- 线路节点：{coverage['line_nodes']} 个（分线路 {_counts_text(coverage['line_nodes_per_line'])}；"
            f"类型 {_counts_text(coverage['line_nodes_per_type'])}），"
            f"线路段 {coverage['line_segments']} 条，项目—节点关联 {coverage['project_node_links']} 条",
            f"- 候选对齐（模糊匹配，未计入事实）：{coverage['candidate_alignments']} 条",
            f"- 问答评测集：{metrics['evaluation']['questions']} 题"
            f"（{_counts_text(metrics['evaluation']['types'])}）",
            "",
            "## 7. 问题清单",
            "",
        ]
    )
    if issues["errors"]:
        lines.append("**错误**")
        lines.append("")
        lines.extend(f"- {error}" for error in issues["errors"])
        lines.append("")
    if issues["warnings"]:
        lines.append("**警告**")
        lines.append("")
        lines.extend(f"- {warning}" for warning in issues["warnings"])
        lines.append("")
    if not issues["errors"] and not issues["warnings"]:
        lines.extend(["未发现质量问题。", ""])

    lines.extend(
        [
            "## 8. 结论与建议",
            "",
            "- 国家级项目、子项、传承人、批次年份与正文覆盖完整，可支撑国家级非遗知识图谱与 RAG 方法验证。",
            "- 省市级地方名录已补入第一至七批，但部分区县保护单位仍待人工核实。",
            f"- 子项经纬度覆盖 {_pct(coverage['coordinate_coverage'])}，"
            f"{coverage['shudao_projects']} 个项目完成蜀道线路归属；"
            f"已构建 {metrics['evaluation']['questions']} 题可复现问答评测集。",
            f"- 蜀道走廊子项正文覆盖 {coverage['shudao_content_items']}/{coverage['shudao_items']}"
            f"（{_pct(coverage['shudao_content_coverage'])}），"
            "其余省市级项目仍缺项目简介，是后续 RAG 语料补充的重点。",
            f"- 当前主要短板是传承人地区字段缺失 {completeness['inheritor_region_missing']} 条、"
            f"省市级与上级项目对齐率偏低（地方项目多为独有），"
            f"以及 {accuracy['secondary_not_public_items']} 条官方公告未公布保护单位明细"
            "（已标记 not_public）。",
            f"- 补充层核验状态：{_counts_text(accuracy['secondary_verification_status'])}；"
            "未公开字段的条目已标注 not_public，不做推测填充。",
            "- 建议下一步在 RAG 流水线中接入评测集，并对蜀道线路项目做点位级坐标校核。",
            "",
            "## 附：统计口径",
            "",
            "- 完整性：必填字段非空率；国家级正文覆盖率按子项统计。",
            "- 唯一性：实体 ID 重复、聚合键重复与对齐对重复。",
            "- 一致性：引用完整性、item_count 一致性与类别体系归一情况。",
            "- 准确性：来源质量、置信度、待核标记与对齐证据覆盖。",
            "- 覆盖度：批次覆盖、跨层级对齐率、年份范围与空间字段可用性。",
            "",
        ]
    )
    return "\n".join(lines)


def write_quality_report(
    settings: Settings | None = None, output_dir: Path | None = None
) -> dict[str, Any]:
    if settings is None:
        from ..config import load_settings

        settings = load_settings()
    metrics = collect_quality_metrics(settings)
    target = output_dir or (ROOT / "doc")
    target.mkdir(parents=True, exist_ok=True)

    markdown_path = target / "data_quality_report.md"
    metrics_path = target / "data_quality_metrics.json"
    markdown_path.write_text(render_markdown(metrics), encoding="utf-8")
    metrics_path.write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "markdown": str(markdown_path),
        "metrics": str(metrics_path),
        "status": metrics["overall"]["status"],
        "dataset": metrics["dataset"],
        "warnings": len(metrics["issues"]["warnings"]),
        "errors": len(metrics["issues"]["errors"]),
    }
