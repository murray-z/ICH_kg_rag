"""从清洗产物构建可复现的问答评测集。

题目与答案全部由 ``data/processed/clean`` 中的结构化数据生成，
每题保留证据实体 ID，便于 RAG 检索结果与答案溯源。
"""

from __future__ import annotations

import collections
import json
from pathlib import Path
from typing import Any, Callable, Iterable

from ..config import ROOT, Settings, load_settings
from ..models import utcnow
from ..normalize.geo import SHUDAO_PROVINCES
from .entities import Alignment, InheritorEntity, ProjectEntity, ProjectItemEntity

OUT_DIR = ROOT / "eval" / "questions"
QUESTIONS_PATH = OUT_DIR / "questions.jsonl"
STATS_PATH = OUT_DIR / "stats.json"

CAPS = {
    "project_category": 90,
    "project_batch": 60,
    "project_year": 40,
    "project_region": 70,
    "inheritor_project": 80,
    "project_inheritors": 35,
    "region_count": 20,
    "cross_level": 50,
    "shudao_line": 25,
    "comparison_year": 20,
}
TOTAL_CAP = 500


def _load(path: Path, model: type) -> list[Any]:
    if not path.exists():
        return []
    return [
        model.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _take(rows: Iterable[Any], limit: int) -> list[Any]:
    ordered = sorted(
        rows,
        key=lambda row: getattr(row, "entity_id", "")
        or getattr(row, "from_entity", ""),
    )
    return ordered[:limit]


class _Builder:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.seen: set[str] = set()
        self.counts: collections.Counter[str] = collections.Counter()

    def add(
        self,
        question: str,
        answer: str,
        question_type: str,
        difficulty: str,
        evidence: list[str],
        answer_type: str = "text",
    ) -> None:
        question = question.strip()
        answer = answer.strip()
        if not question or not answer or question in self.seen:
            return
        if self.counts[question_type] >= CAPS.get(question_type, 0):
            return
        if len(self.rows) >= TOTAL_CAP:
            return
        self.seen.add(question)
        self.counts[question_type] += 1
        self.rows.append(
            {
                "id": f"q{len(self.rows) + 1:04d}",
                "question": question,
                "answer": answer,
                "answer_type": answer_type,
                "question_type": question_type,
                "difficulty": difficulty,
                "evidence": evidence,
                "source": "ichkg_clean",
            }
        )


def _primary_region(item: ProjectItemEntity) -> str:
    return item.region_raw or item.protection_unit


def _project_provinces(project: ProjectEntity) -> set[str]:
    return {
        region.get("province", "")
        for region in project.regions
        if region.get("province")
    }


# 评测范围：蜀道主体省份。重庆仅渝东南土家族区域，与蜀道无关，故不纳入。
EVAL_PROVINCES = SHUDAO_PROVINCES - {"重庆市"}


def _primary_province(project: ProjectEntity) -> str:
    provinces = _project_provinces(project)
    for province in ("四川省", "陕西省", "甘肃省", "重庆市"):
        if province in provinces:
            return province
    return sorted(provinces)[0] if provinces else ""


def _shudao_related(project: ProjectEntity) -> bool:
    """项目是否已归属蜀道线路（即位于蜀道走廊内）。"""
    return bool(project.shudao_lines)


def _in_shudao_province(project: ProjectEntity) -> bool:
    """项目是否位于蜀道主体省份（四川、陕西、甘肃）。"""
    return bool(_project_provinces(project) & EVAL_PROVINCES)


def _unique(values: Iterable[Any]) -> bool:
    return len(set(values)) == 1


def _round_robin(
    rows: Iterable[Any], key: Callable[[Any], str], limit: int
) -> list[Any]:
    """按分组轮询取样，保证各省份/各线路在评测集中都有覆盖。"""
    buckets: dict[str, list[Any]] = collections.defaultdict(list)
    for row in rows:
        buckets[key(row)].append(row)
    for bucket in buckets.values():
        bucket.sort(key=lambda row: getattr(row, "entity_id", ""))
    ordered: list[Any] = []
    keys = sorted(buckets)
    while len(ordered) < limit and any(buckets[k] for k in keys):
        for bucket_key in keys:
            if buckets[bucket_key]:
                ordered.append(buckets[bucket_key].pop(0))
            if len(ordered) >= limit:
                break
    return ordered


def build_questions(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or load_settings()
    clean = settings.processed_dir / "clean"
    projects = _load(clean / "projects.jsonl", ProjectEntity)
    items = _load(clean / "project_items.jsonl", ProjectItemEntity)
    inheritors = _load(clean / "inheritors.jsonl", InheritorEntity)
    alignments = _load(clean / "alignments.jsonl", Alignment)

    by_id = {project.entity_id: project for project in projects}
    items_by_project: dict[str, list[ProjectItemEntity]] = collections.defaultdict(list)
    for item in items:
        items_by_project[item.project_id].append(item)
    inheritors_by_project: dict[str, list[InheritorEntity]] = collections.defaultdict(list)
    for inheritor in inheritors:
        if inheritor.project_id:
            inheritors_by_project[inheritor.project_id].append(inheritor)

    builder = _Builder()

    # 同名项目可能跨层级/跨批次出现，先按名称汇总可能答案，避免一题多解。
    name_categories: dict[str, set[str]] = collections.defaultdict(set)
    name_years: dict[str, set[str]] = collections.defaultdict(set)
    name_batches: dict[str, set[str]] = collections.defaultdict(set)
    name_lines: dict[str, set[tuple[str, ...]]] = collections.defaultdict(set)
    name_regions: dict[str, set[str]] = collections.defaultdict(set)
    name_inheritors: dict[str, set[frozenset[str]]] = collections.defaultdict(set)
    for project in projects:
        name_categories[project.name].add(project.category)
        name_years[project.name].add(project.batch_year)
        if project.level == "国家级":
            name_batches[project.name].add(project.batch)
        name_lines[project.name].add(tuple(project.shudao_lines))
        people = inheritors_by_project.get(project.entity_id, [])
        if people:
            name_inheritors[project.name].add(frozenset(p.name for p in people))
    for project in projects:
        for item in items_by_project.get(project.entity_id, []):
            region = _primary_region(item)
            if region:
                name_regions[project.name].add(region)

    def add_project_samples(
        rows: Iterable[ProjectEntity],
        question_type: str,
        difficulty: str,
        render: Callable[[ProjectEntity], tuple[str, str] | None],
    ) -> None:
        ordered = _round_robin(rows, _primary_province, CAPS[question_type] * 4)
        for project in ordered:
            rendered = render(project)
            if rendered is None:
                continue
            question, answer = rendered
            builder.add(question, answer, question_type, difficulty, [project.entity_id])

    eligible = [
        p for p in projects
        if p.category and p.hierarchy_status and _shudao_related(p)
    ]
    add_project_samples(
        eligible, "project_category", "easy",
        lambda p: (
            (f"《{p.name}》属于哪一类非物质文化遗产？", p.category)
            if _unique(name_categories[p.name]) else None
        ),
    )
    add_project_samples(
        [
            p for p in projects
            if p.level == "国家级" and p.batch and p.batch_year and _shudao_related(p)
        ],
        "project_batch", "easy",
        lambda p: (
            (f"《{p.name}》是第几批国家级非物质文化遗产代表性项目？", p.batch)
            if _unique(name_batches[p.name]) else None
        ),
    )
    add_project_samples(
        [p for p in projects if p.batch_year and _shudao_related(p)],
        "project_year", "easy",
        lambda p: (
            (f"《{p.name}》是哪一年公布的非物质文化遗产项目？", p.batch_year)
            if _unique(name_years[p.name]) else None
        ),
    )

    for project in _round_robin(
        [p for p in projects if _shudao_related(p)],
        _primary_province,
        CAPS["project_region"] * 4,
    ):
        regions = {_primary_region(i) for i in items_by_project.get(project.entity_id, [])}
        regions.discard("")
        if len(regions) == 1 and _unique(name_regions[project.name]):
            builder.add(
                f"《{project.name}》的申报地区或单位是哪里？",
                regions.pop(),
                "project_region",
                "easy",
                [project.entity_id],
            )

    for project in _round_robin(
        [p for p in projects if _in_shudao_province(p)],
        _primary_province,
        CAPS["project_inheritors"] * 6,
    ):
        people = inheritors_by_project.get(project.entity_id, [])
        if 1 <= len(people) <= 5 and _unique(name_inheritors[project.name]):
            names = "、".join(sorted({person.name for person in people}))
            builder.add(
                f"哪些国家级代表性传承人与《{project.name}》相关？",
                names,
                "project_inheritors",
                "medium",
                [project.entity_id, *[person.entity_id for person in people]],
            )

    # 传承人同名同地区可能对应不同项目，按 (姓名, 地区) 汇总答案，歧义项跳过。
    inheritor_answers: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for inheritor in inheritors:
        region = inheritor.province or inheritor.city or inheritor.county
        inheritor_answers[(inheritor.name, region)].add(inheritor.project_name)
    shudao_project_ids = {p.entity_id for p in projects if p.shudao_lines}
    scoped_inheritors = [h for h in inheritors if h.project_id in shudao_project_ids]
    for inheritor in _take(scoped_inheritors, CAPS["inheritor_project"] * 2):
        if not inheritor.project_name:
            continue
        region = inheritor.province or inheritor.city or inheritor.county
        if not _unique(inheritor_answers[(inheritor.name, region)]):
            continue
        suffix = f"（{region}）" if region else ""
        builder.add(
            f"传承人{inheritor.name}{suffix}的代表性项目是什么？",
            inheritor.project_name,
            "inheritor_project",
            "medium",
            [inheritor.entity_id],
        )

    # 地区项目数量：按城市统计国家级子项对应的去重主项目
    counts: dict[str, set[str]] = collections.defaultdict(set)
    for item in items:
        if item.level != "国家级" or not item.city:
            continue
        if item.province not in EVAL_PROVINCES:
            continue
        counts[f"{item.province}{item.city}"].add(item.project_id)
    for region, project_ids in sorted(counts.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        if 2 <= len(project_ids) <= 30:
            builder.add(
                f"{region}共有多少项国家级非物质文化遗产代表性项目？",
                str(len(project_ids)),
                "region_count",
                "medium",
                sorted(project_ids),
                answer_type="integer",
            )

    cross_candidates = [
        alignment
        for alignment in alignments
        if alignment.from_entity.startswith("proj_sc_")
        and alignment.to_entity.startswith("proj_nat_")
        and alignment.level in {"exact", "alias"}
    ]
    for alignment in _take(cross_candidates, CAPS["cross_level"] * 4):
        source = by_id.get(alignment.from_entity)
        target = by_id.get(alignment.to_entity)
        if not source or not target or source.level != "省级" or target.level != "国家级":
            continue
        builder.add(
            f"省级非遗项目《{source.name}》对应哪个国家级项目？",
            target.name,
            "cross_level",
            "medium",
            [source.entity_id, target.entity_id],
        )

    # 线路题按线路轮询取样，确保金牛、米仓、阴平、荔枝四条线都有覆盖。
    line_rows = [
        project
        for project in projects
        if len(project.shudao_lines) == 1 and _unique(name_lines[project.name])
    ]
    for project in _round_robin(
        line_rows,
        lambda project: project.shudao_lines[0],
        CAPS["shudao_line"] * 4,
    ):
        builder.add(
            f"非遗项目《{project.name}》属于蜀道哪条线路？",
            project.shudao_lines[0],
            "shudao_line",
            "medium",
            [project.entity_id],
        )

    grouped: dict[str, list[ProjectEntity]] = collections.defaultdict(list)
    for project in projects:
        if (
            project.level == "国家级"
            and project.category
            and project.batch_year.isdigit()
            and _in_shudao_province(project)
        ):
            grouped[project.category].append(project)
    comparisons = 0
    for category in sorted(grouped):
        ranked = sorted(grouped[category], key=lambda p: (int(p.batch_year), p.entity_id))
        for first, second in zip(ranked, ranked[1:]):
            if first.batch_year == second.batch_year:
                continue
            if not (
                _unique(name_years[first.name]) and _unique(name_years[second.name])
            ):
                continue
            builder.add(
                f"《{first.name}》和《{second.name}》哪一个公布年份更早？",
                first.name,
                "comparison_year",
                "hard",
                [first.entity_id, second.entity_id],
            )
            comparisons += 1
            if comparisons >= CAPS["comparison_year"]:
                break
        if comparisons >= CAPS["comparison_year"]:
            break

    return {
        "generated_at": utcnow(),
        "total": len(builder.rows),
        "types": dict(sorted(builder.counts.items())),
        "questions": builder.rows,
    }


def write_eval_set(settings: Settings | None = None) -> dict[str, Any]:
    payload = build_questions(settings)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with QUESTIONS_PATH.open("w", encoding="utf-8") as fh:
        for row in payload["questions"]:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    stats = {key: value for key, value in payload.items() if key != "questions"}
    stats["path"] = str(QUESTIONS_PATH.relative_to(ROOT))
    STATS_PATH.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "questions": payload["total"],
        "types": payload["types"],
        "path": str(QUESTIONS_PATH),
        "stats": str(STATS_PATH),
    }
