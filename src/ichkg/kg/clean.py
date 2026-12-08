"""字段清洗与实体去重层。

输入：``data/processed`` 下各数据源的结构化 JSONL。
输出：``data/processed/clean`` 下的主项目、子项、传承人与跨源对齐记录。

核心处理：
1. 文本归一化，修复四川 PDF 折行导致的名称/地区错位；
2. 把“申报地区或单位”拆成省/市/县/镇与保护单位；
3. 国家级项目按项目编号聚合为主项目，下设子项；
4. 省/市级项目按“名称 + 类别”聚合，并与国家级项目做名称对齐；
5. 传承人按“姓名 + 项目 + 地区”消歧，同时用 OpenKG 关系层做 same_as。
"""

from __future__ import annotations

import collections
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from ..config import Settings, load_settings
from ..models import utcnow
from ..normalize.category import categories_compatible, normalize_category
from ..normalize.geo import COORD_SOURCE, coordinate, shudao_match
from ..normalize.region import (
    RegionInfo,
    parse_region_list,
    parse_region_piece,
    repair_name_region,
)
from ..normalize.text import normalize_name, normalize_width
from .entities import Alignment, InheritorEntity, ProjectEntity, ProjectItemEntity
from .content import enrich_content, load_content_records
from .linegraph import build_line_graph, load_line_nodes
from .regionfix import apply_region_overrides, load_region_overrides

CLEAN_DIRNAME = "clean"

# 公开官方来源：用于补充层条目的核验留痕
SICHUAN_4TH_NOTICE = "https://www.sc.gov.cn/10462/10883/11066/2014/6/25/10305712.shtml"
GUANGYUAN_5TH_NOTICE = "http://gy.newssc.org/system/20180223/002368428.html"

_CN_DIGITS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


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


def _write_jsonl(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def _text(value: Any) -> str:
    """名称等短文本：全半角统一并去掉所有空白。"""
    return re.sub(r"\s+", "", normalize_width(str(value or "")))


def _display(value: Any) -> str:
    """展示用文本：括号统一为中文括号。"""
    text = _text(value)
    return text.replace("(", "（").replace(")", "）")


def base_name(name: str) -> str:
    """去掉末尾括号别名，如 剪纸（蔚县剪纸） -> 剪纸。"""
    current = name.strip()
    while True:
        stripped = re.sub(r"[（(][^（）()]*[）)]\s*$", "", current).strip()
        if not stripped or stripped == current:
            break
        current = stripped
    return current


def inner_aliases(name: str) -> list[str]:
    """提取括号内的别名，如 剪纸（蔚县剪纸） -> [蔚县剪纸]。"""
    return [item.strip() for item in re.findall(r"[（(]([^（）()]+)[）)]", name) if item.strip()]


def norm_code(code: Any) -> str:
    """项目/传承人编号归一化，用于跨源对齐。"""
    return re.sub(r"\s+", "", normalize_width(str(code or ""))).upper()


def batch_info(raw: Any) -> tuple[str, str]:
    text = normalize_width(str(raw or ""))
    match = re.search(r"第[一二三四五六七八九十]+批", text)
    batch = match.group(0) if match else ""
    year_match = re.search(r"(?:19|20)\d{2}", text)
    year = year_match.group(0) if year_match else ""
    return batch, year


def batch_rank(batch: str) -> int:
    match = re.search(r"第([一二三四五六七八九十]+)批", batch or "")
    if not match:
        return 99
    return _CN_DIGITS.get(match.group(1), 99)


def year_from_url(url: Any) -> str:
    """从来源页/公报 PDF 的 URL 中提取发布年份。"""
    text = str(url or "")
    match = re.search(r"/((?:19|20)\d{2})[/_]", text)
    if match:
        return match.group(1)
    match = re.search(r"/((?:19|20)\d{2})\d{4}", text)
    if match:
        return match.group(1)
    return ""


def _region_key(info: RegionInfo) -> tuple[str, str, str, str]:
    return (info.province, info.city, info.county, info.town)


def _dedupe_regions(items: Iterable[ProjectItemEntity]) -> list[dict]:
    seen: dict[tuple[str, str, str, str], dict] = {}
    for item in items:
        for region in item.all_regions:
            info = RegionInfo(**region)
            key = _region_key(info)
            if not any(key):
                continue
            seen.setdefault(key, region)
    return list(seen.values())


def _dedupe_units(values: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for value in values:
        text = value.strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)


def _pick_canonical(names: list[str]) -> str:
    """同名组里选出现次数最多、且更短的名称为主名称。"""
    counter = collections.Counter(base_name(name) for name in names)
    return max(counter, key=lambda name: (counter[name], -len(name)))


_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

# 历史县名统一到现行行政区名，原始写法仍保留在 ``region_raw`` 与 ``all_regions``
CANONICAL_COUNTIES = {
    "北川县": "北川羌族自治县",
    "安县": "安州区",
    "达县": "达川区",
    "南郑县": "南郑区",
}


def _infer_county(item: ProjectItemEntity) -> str:
    """从保护单位名中提取唯一县区（如“旺苍县文化馆”），无可靠线索时返回空串。"""
    candidates: set[str] = set()
    for unit in [item.protection_unit, *item.protection_units]:
        if not unit:
            continue
        info = parse_region_piece(_display(unit))
        if info.county:
            candidates.add(info.county)
    return next(iter(candidates)) if len(candidates) == 1 else ""


def _min_confidence(values: Iterable[str]) -> str:
    ranks = [_CONFIDENCE_RANK.get(value, 2) for value in values if value]
    if not ranks:
        return "high"
    target = min(ranks)
    return next(key for key, rank in _CONFIDENCE_RANK.items() if rank == target)


def _merge_source_quality(values: Iterable[str]) -> str:
    qualities = {value or "official" for value in values}
    if len(qualities) == 1:
        return next(iter(qualities))
    return "mixed"


# ---------------------------------------------------------------------------
# 国家级项目
# ---------------------------------------------------------------------------


def build_national_projects(rows: list[dict]) -> tuple[list[ProjectEntity], list[ProjectItemEntity]]:
    grouped: dict[str, list[ProjectItemEntity]] = collections.defaultdict(list)

    for row in rows:
        name = _display(row.get("title", ""))
        if not name:
            continue
        code_raw = str(row.get("num") or "").strip()
        code = norm_code(code_raw)
        if not code:
            continue
        batch, year = batch_info(row.get("rx_time", ""))
        region = parse_region_piece(_display(row.get("province", "")))
        explicit_unit = _display(row.get("protect_unit", ""))
        protection_units = _dedupe_units([explicit_unit, region.protection_unit])
        category_raw = _display(row.get("type", ""))
        content_text = str(row.get("content", "") or "")
        item = ProjectItemEntity(
            entity_id="item_nat_" + _stable(("item_nat", str(row.get("id", "")), name, code)),
            project_id="",
            name=name,
            name_norm=normalize_name(base_name(name)),
            category=normalize_category(category_raw),
            category_raw=category_raw,
            batch=batch,
            batch_year=year,
            level="国家级",
            source_id="ihchina_projects",
            source_key=str(row.get("id", "")),
            code=code_raw,
            region_raw=_display(row.get("province", "")),
            province=region.province,
            city=region.city,
            county=region.county,
            town=region.town,
            protection_unit=explicit_unit or region.protection_unit,
            all_regions=[region.as_dict()],
            protection_units=protection_units,
            project_type=_display(row.get("cate", "")),
            content=content_text,
            content_source="ihchina_projects" if content_text.strip() else "",
            content_url=(
                f"https://www.ihchina.cn/project_details/{row.get('id', '')}/"
                if content_text.strip()
                else ""
            ),
            content_confidence="high" if content_text.strip() else "",
            source_quality="official",
            confidence="high",
            verification_status="official",
            verification_method="official_list",
        )
        grouped[code].append(item)

    projects: list[ProjectEntity] = []
    for code, items in grouped.items():
        canonical = _pick_canonical([item.name for item in items])
        aliases = _dedupe_units(
            [item.name for item in items] + [base_name(item.name) for item in items]
        )
        categories = collections.Counter(item.category for item in items if item.category)
        category = categories.most_common(1)[0][0] if categories else ""
        raw_categories = collections.Counter(
            item.category_raw for item in items if item.category_raw
        )
        category_raw = raw_categories.most_common(1)[0][0] if raw_categories else ""
        batches = sorted({item.batch for item in items if item.batch}, key=batch_rank)
        years = sorted({item.batch_year for item in items if item.batch_year})
        project_id = "proj_nat_" + _stable(("national", code))
        project = ProjectEntity(
            entity_id=project_id,
            name=canonical,
            name_norm=normalize_name(canonical),
            category=category,
            category_raw=category_raw,
            level="国家级",
            code=items[0].code,
            batch=batches[0] if batches else "",
            batch_year=years[0] if years else "",
            item_count=len(items),
            protection_units=_dedupe_units(
                unit for item in items for unit in item.protection_units
            ),
            regions=_dedupe_regions(items),
            aliases=aliases,
            sources=["ihchina_projects"],
            source_quality="official",
            confidence="high",
        )
        for item in items:
            item.project_id = project_id
        projects.append(project)

    return projects, [item for items in grouped.values() for item in items]


# ---------------------------------------------------------------------------
# 省/市级项目
# ---------------------------------------------------------------------------


def build_regional_projects(
    rows: list[dict],
    source_id: str,
    level: str,
    id_prefix: str,
    default_province: str,
    default_city: str,
) -> tuple[list[ProjectEntity], list[ProjectItemEntity]]:
    grouped: dict[tuple[str, str], list[ProjectItemEntity]] = collections.defaultdict(list)

    for index, row in enumerate(rows):
        raw_name = _display(row.get("name", ""))
        if not raw_name:
            continue
        name, parts = repair_name_region(raw_name, _display(row.get("region", "")))
        name = _display(name)
        regions = parse_region_list(parts, default_province, default_city)
        primary = next(
            (region for region in regions if region.city or region.county or region.town),
            regions[0] if regions else RegionInfo(raw=_display(row.get("region", ""))),
        )
        batch, year = batch_info(row.get("batch", ""))
        explicit_year = str(row.get("batch_year") or "").strip()
        if explicit_year:
            year = explicit_year
        if not year:
            year = year_from_url(row.get("source_url", ""))
        raw_region = _display(row.get("region", ""))
        category_raw = _display(row.get("category", ""))
        category = normalize_category(category_raw)
        row_source_id = str(row.get("source_id") or source_id)
        source_quality = str(row.get("source_quality") or "official")
        confidence = str(row.get("confidence") or "high")
        verified = bool(row.get("verify") or False)
        if source_quality == "official":
            verification_status, verification_method = "official", "official_list"
        elif str(row.get("verification_status") or ""):
            verification_status = str(row.get("verification_status"))
            verification_method = str(row.get("verification_method") or "")
        elif row_source_id == "scgov_provincial_supplement":
            verification_status = "count_verified"
            verification_method = "official_notice_count_match"
        elif row_source_id == "guangyuan_municipal_supplement":
            if verified:
                # 官方公告仅公布项目名称，未公布保护单位/县区
                verification_status = "not_public"
                verification_method = "official_notice_units_missing"
            else:
                verification_status = "source_corroborated"
                verification_method = "official_statistics_table"
        elif verified:
            verification_status = "not_public"
            verification_method = "official_notice_units_missing"
        else:
            verification_status, verification_method = "unverified", ""
        verification_url = str(row.get("verification_url") or "")
        if not verification_url:
            if row_source_id == "scgov_provincial_supplement":
                verification_url = SICHUAN_4TH_NOTICE
            elif row_source_id == "guangyuan_municipal_supplement":
                verification_url = (
                    GUANGYUAN_5TH_NOTICE if verified else str(row.get("source_url") or "")
                )
        item = ProjectItemEntity(
            entity_id=id_prefix
            + "_item_"
            + _stable((row_source_id, name, batch, raw_region, str(index))),
            project_id="",
            name=name,
            name_norm=normalize_name(base_name(name)),
            category=category,
            category_raw=category_raw,
            batch=batch,
            batch_year=year,
            level=level,
            source_id=row_source_id,
            source_key=str(row.get("num", "")) or str(index),
            code=str(row.get("num", "")),
            region_raw=raw_region,
            province=primary.province,
            city=primary.city,
            county=primary.county,
            town=primary.town,
            protection_unit=primary.protection_unit,
            all_regions=[region.as_dict() for region in regions],
            protection_units=_dedupe_units(region.raw for region in regions if region.protection_unit),
            project_type=level,
            source_url=str(row.get("source_url", "") or ""),
            source_quality=source_quality,
            confidence=confidence,
            verify=verified,
            evidence=str(row.get("evidence", "") or ""),
            verify_note=str(row.get("verify_note", "") or ""),
            verification_status=verification_status,
            verification_method=verification_method,
            verification_url=verification_url,
        )
        grouped[(normalize_name(base_name(name)), category)].append(item)

    projects: list[ProjectEntity] = []
    for (name_key, category), items in grouped.items():
        canonical = _pick_canonical([item.name for item in items])
        aliases = _dedupe_units(
            [item.name for item in items] + [base_name(item.name) for item in items]
        )
        batches = sorted({item.batch for item in items if item.batch}, key=batch_rank)
        years = sorted({item.batch_year for item in items if item.batch_year})
        project_id = f"{id_prefix}_proj_" + _stable((level, name_key, category))
        raw_categories = collections.Counter(
            item.category_raw for item in items if item.category_raw
        )
        project = ProjectEntity(
            entity_id=project_id,
            name=canonical,
            name_norm=name_key or normalize_name(canonical),
            category=category,
            category_raw=raw_categories.most_common(1)[0][0] if raw_categories else "",
            level=level,
            code=items[0].code,
            batch=batches[0] if batches else "",
            batch_year=years[0] if years else "",
            item_count=len(items),
            protection_units=_dedupe_units(
                unit for item in items for unit in item.protection_units
            ),
            regions=_dedupe_regions(items),
            aliases=aliases,
            sources=_dedupe_units(item.source_id for item in items),
            source_quality=_merge_source_quality(item.source_quality for item in items),
            confidence=_min_confidence(item.confidence for item in items),
            verify=any(item.verify for item in items),
            evidence=_dedupe_units(item.evidence for item in items if item.evidence),
        )
        for item in items:
            item.project_id = project_id
        projects.append(project)

    return projects, [item for items in grouped.values() for item in items]


# ---------------------------------------------------------------------------
# 传承人
# ---------------------------------------------------------------------------


def _pua_normalize(text: str) -> str:
    """去掉私用区字符（PDF/字体映射残留），便于名称比较。"""
    return re.sub(r"[\ue000-\uf8ff]", "", text)


def _name_compatible(project: ProjectEntity, project_name: str) -> bool:
    """判断传承人项目名与候选主项目是否指向同一项目。"""
    target = normalize_name(project_name)
    if not target:
        return False
    variants = _project_name_keys(project)
    if target in variants:
        return True

    target_pua = _pua_normalize(target)
    if not target_pua:
        return False
    for variant in variants:
        variant_pua = _pua_normalize(variant)
        if variant_pua == target_pua:
            return True
        if target_pua in variant_pua or variant_pua in target_pua:
            return True
        if SequenceMatcher(None, target_pua, variant_pua).ratio() >= 0.8:
            return True
    return False


def _resolve_inheritor_project(
    project_name: str,
    project_code: str,
    projects_by_code: dict[str, ProjectEntity],
    projects_by_name: dict[str, list[ProjectEntity]],
) -> ProjectEntity | None:
    """项目名优先、编号兜底。

    传承人的 ``project_num`` 存在少量串号（如晋剧写成川剧编号），
    直接按编号映射会错误关联；因此先按项目名解析，仅当名称不可用
    且编号对应项目的名称与之兼容时才回退到编号。
    """
    name_key = normalize_name(project_name)
    base_key = normalize_name(base_name(project_name))
    for key in dict.fromkeys(key for key in (name_key, base_key) if key):
        candidates = projects_by_name.get(key) or []
        if not candidates:
            continue
        if len(candidates) == 1:
            return candidates[0]
        coded = [project for project in candidates if norm_code(project.code) == project_code]
        if len(coded) == 1:
            return coded[0]
        named = [project for project in candidates if normalize_name(project.name) == key]
        if len(named) == 1:
            return named[0]
        return None

    project = projects_by_code.get(project_code)
    if project is not None and _name_compatible(project, project_name):
        return project
    return None


def _repair_inheritor_project_name(
    project_name: str, project: ProjectEntity | None
) -> str:
    """修复上游截断、私用区字符或拼写差异导致的传承人项目名。

    仅处理明确缺陷，不覆盖正常的子项别名：
    1. 括号未闭合（如“蒸馏酒传统酿造技艺（沱牌曲酒传统酿造技艺”）；
    2. 名称含私用区字符（如“\\ue81b舞”）；
    3. 与项目标准名/别名高度相似但存在错字、漏字或语序差异
       （如“陈氏太级拳”“布依盘歌”“沙力博尔”）。
    多值字段（含逗号）保持原样，避免误合并。
    """
    if project is None:
        return project_name
    if re.search(r"[\ue000-\uf8ff]", project_name):
        return project.name
    if project_name.count("（") != project_name.count("）"):
        for candidate in [project.name, *project.aliases]:
            if candidate.startswith(project_name) and candidate.count("（") == candidate.count("）"):
                return candidate
        return project.name

    candidates = [project.name, *project.aliases]
    if project_name in candidates or "," in project_name or "，" in project_name:
        return project_name
    best = max(candidates, key=lambda candidate: SequenceMatcher(None, project_name, candidate).ratio())
    if SequenceMatcher(None, project_name, best).ratio() >= 0.85:
        return best
    return project_name


def build_inheritors(
    rows: list[dict],
    projects_by_code: dict[str, ProjectEntity],
    projects_by_name: dict[str, list[ProjectEntity]],
) -> tuple[list[InheritorEntity], dict[str, str]]:
    inheritors: list[InheritorEntity] = []
    seen_ids: set[str] = set()
    by_num: dict[str, str] = {}

    for row in rows:
        name = _display(row.get("title", ""))
        if not name:
            continue
        project_name = _display(row.get("project", ""))
        project_code = norm_code(row.get("project_num", ""))
        project = _resolve_inheritor_project(
            project_name, project_code, projects_by_code, projects_by_name
        )
        project_name = _repair_inheritor_project_name(project_name, project)

        region = parse_region_piece(_display(row.get("province", "")))
        batch, year = batch_info(row.get("rx_time", ""))
        num = norm_code(row.get("num", ""))

        if num:
            entity_id = "inh_" + _stable(("inheritor", num))
            by_num.setdefault(num, entity_id)
        else:
            # 第六批传承人没有个人编号，用姓名 + 项目 + 地区消歧
            entity_id = "inh_" + _stable(
                ("inheritor", name, project_name, region.province, region.city, region.county)
            )
        if entity_id in seen_ids:
            continue
        seen_ids.add(entity_id)

        inheritors.append(
            InheritorEntity(
                entity_id=entity_id,
                name=name,
                name_norm=normalize_name(name),
                project_id=project.entity_id if project else "",
                project_name=project_name,
                category=normalize_category(_display(row.get("type", ""))),
                category_raw=_display(row.get("type", "")),
                batch=batch,
                batch_year=year,
                gender=_display(row.get("sex", "")),
                ethnicity=_display(row.get("nation", "")),
                region_raw=_display(row.get("province", "")),
                province=region.province,
                city=region.city,
                county=region.county,
                level="国家级",
                source_id="ihchina_inheritors",
                source_key=str(row.get("id", "")),
                region_source="ihchina" if (region.province or region.city or region.county) else "",
                region_confidence="high" if (region.province or region.city or region.county) else "",
            )
        )

    return inheritors, by_num


# ---------------------------------------------------------------------------
# 跨源与跨层级对齐
# ---------------------------------------------------------------------------


def _project_name_keys(project: ProjectEntity) -> set[str]:
    keys: set[str] = set()
    for alias in [project.name, *project.aliases]:
        for variant in [alias, base_name(alias), *inner_aliases(alias)]:
            key = normalize_name(variant)
            if key:
                keys.add(key)
    return keys


def build_project_name_index(
    projects: Iterable[ProjectEntity],
) -> dict[str, list[ProjectEntity]]:
    """按名称（含别名、去括号基名、括号内子名）索引主项目。"""
    index: dict[str, list[ProjectEntity]] = collections.defaultdict(list)
    seen: dict[str, set[str]] = collections.defaultdict(set)
    for project in projects:
        for key in _project_name_keys(project):
            if project.entity_id in seen[key]:
                continue
            seen[key].add(project.entity_id)
            index[key].append(project)
    return index


class NameIndex:
    """按名称索引主项目，供省/市级项目向国家级项目对齐。"""

    def __init__(self, projects: list[ProjectEntity]):
        self.by_name: dict[str, list[ProjectEntity]] = collections.defaultdict(list)
        self.by_name_category: dict[tuple[str, str], ProjectEntity] = {}
        self.entries: list[tuple[str, ProjectEntity]] = []
        seen: set[tuple[str, str]] = set()
        for project in projects:
            for key in _project_name_keys(project):
                self.by_name[key].append(project)
                self.by_name_category.setdefault((key, project.category), project)
                pair = (key, project.entity_id)
                if pair not in seen:
                    seen.add(pair)
                    self.entries.append((key, project))

    def match(self, name: str, category: str) -> tuple[ProjectEntity, str] | None:
        for variant in [name, base_name(name), *inner_aliases(name)]:
            key = normalize_name(variant)
            if not key:
                continue
            if category and (key, category) in self.by_name_category:
                return self.by_name_category[(key, category)], "exact"
            candidates = self.by_name.get(key) or []
            if len(candidates) == 1:
                return candidates[0], "alias"
            same_category = [item for item in candidates if item.category == category]
            if len(same_category) == 1:
                return same_category[0], "alias"
        return None

    def match_fuzzy(
        self, name: str, category: str, threshold: float = 0.88
    ) -> tuple[ProjectEntity, str] | None:
        """名称高度相似且门类兼容时判定为同一项目，避免跨门类误配。"""
        target = normalize_name(base_name(name))
        if len(target) < 2:
            return None
        best: ProjectEntity | None = None
        best_ratio = threshold
        for key, project in self.entries:
            if abs(len(key) - len(target)) > 3 or key[:1] != target[:1]:
                continue
            if not categories_compatible(category, project.category):
                continue
            ratio = SequenceMatcher(None, target, key).ratio()
            if ratio >= best_ratio and (best is None or ratio > best_ratio):
                best, best_ratio = project, ratio
        return (best, "fuzzy") if best is not None else None


def align_projects(
    targets: list[ProjectEntity],
    index: NameIndex,
    confidence_exact: float,
    confidence_alias: float,
    confidence_fuzzy: float = 0.72,
) -> tuple[list[Alignment], dict[str, int]]:
    alignments: list[Alignment] = []
    stats = {"exact": 0, "alias": 0, "fuzzy": 0, "miss": 0}
    for project in targets:
        matched = index.match(project.name, project.category)
        level = matched[1] if matched else ""
        if matched is None:
            matched = index.match_fuzzy(project.name, project.category)
            level = "fuzzy" if matched else ""
        if matched is None:
            stats["miss"] += 1
            continue
        target = matched[0]
        stats[level] += 1
        confidence = {
            "exact": confidence_exact,
            "alias": confidence_alias,
            "fuzzy": confidence_fuzzy,
        }[level]
        evidence = f"name_match:{base_name(project.name)}"
        if level == "fuzzy":
            evidence = f"fuzzy_name_match:{project.name}->{target.name}"
        alignments.append(
            Alignment(
                from_entity=project.entity_id,
                to_entity=target.entity_id,
                relation="same_as" if level != "fuzzy" else "candidate_same_as",
                level=level,
                confidence=confidence,
                evidence=evidence,
            )
        )
    return alignments, stats


def align_openkg(
    nodes: list[dict],
    projects_by_code: dict[str, ProjectEntity],
    inheritors_by_num: dict[str, str],
) -> tuple[list[Alignment], dict[str, int]]:
    alignments: list[Alignment] = []
    stats = {
        "openkg_projects": 0,
        "openkg_projects_matched": 0,
        "openkg_inheritors": 0,
        "openkg_inheritors_matched": 0,
    }
    for node in nodes:
        node_type = node.get("type")
        attrs = node.get("attrs") or {}
        code = norm_code(attrs.get("id", ""))
        if node_type == "非遗项目":
            stats["openkg_projects"] += 1
            project = projects_by_code.get(code)
            if project is None:
                continue
            stats["openkg_projects_matched"] += 1
            alignments.append(
                Alignment(
                    from_entity=f"openkg:project:{attrs.get('id', '')}",
                    to_entity=project.entity_id,
                    relation="same_as",
                    level="exact",
                    confidence=0.95,
                    evidence="openkg_id=project_code",
                )
            )
        elif node_type == "传承人":
            stats["openkg_inheritors"] += 1
            target = inheritors_by_num.get(code)
            if target is None:
                continue
            stats["openkg_inheritors_matched"] += 1
            alignments.append(
                Alignment(
                    from_entity=f"openkg:inheritor:{attrs.get('id', '')}",
                    to_entity=target,
                    relation="same_as",
                    level="exact",
                    confidence=0.95,
                    evidence="openkg_id=inheritor_num",
                )
            )
    return alignments, stats


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _stable(parts: Iterable[str]) -> str:
    from ..normalize.text import stable_key

    return stable_key(*[str(part) for part in parts])


def _batch_sequence(last: int) -> list[str]:
    names = ["第一批", "第二批", "第三批", "第四批", "第五批", "第六批", "第七批"]
    return names[:last]


def _audit_integrity(
    projects: list[ProjectEntity],
    items: list[ProjectItemEntity],
    inheritors: list[InheritorEntity],
    alignments: list[Alignment],
) -> dict[str, Any]:
    """对清洗产物做主键、引用、字段与批次覆盖审计。"""
    errors: list[str] = []
    warnings: list[str] = []

    project_ids = {project.entity_id for project in projects}
    inheritor_ids = {inheritor.entity_id for inheritor in inheritors}

    def _duplicate_keys(values: Iterable[str]) -> int:
        counter = collections.Counter(value for value in values if value)
        return sum(count - 1 for count in counter.values() if count > 1)

    def _missing_required(rows: Iterable[Any], fields: tuple[str, ...]) -> int:
        return sum(
            1
            for row in rows
            if any(not str(getattr(row, field, "") or "").strip() for field in fields)
        )

    project_required = ("entity_id", "name", "name_norm", "category", "level")
    item_required = (
        "entity_id", "project_id", "name", "name_norm", "category", "level", "source_id",
    )
    inheritor_required = ("entity_id", "name", "name_norm")

    primary_keys = {
        "project_entity_id_duplicates": _duplicate_keys(p.entity_id for p in projects),
        "item_entity_id_duplicates": _duplicate_keys(i.entity_id for i in items),
        "inheritor_entity_id_duplicates": _duplicate_keys(h.entity_id for h in inheritors),
        "regional_project_name_category_duplicates": sum(
            count - 1
            for count in collections.Counter(
                (p.level, p.name_norm, p.category)
                for p in projects
                if p.level != "国家级"
            ).values()
            if count > 1
        ),
        "alignment_pair_duplicates": _duplicate_keys(
            f"{a.from_entity}->{a.to_entity}" for a in alignments
        ),
    }

    known_entities = project_ids | inheritor_ids
    item_counts = collections.Counter(item.project_id for item in items)
    referential = {
        "items_with_unknown_project": sum(
            1 for item in items if item.project_id not in project_ids
        ),
        "inheritors_with_unknown_project": sum(
            1
            for inheritor in inheritors
            if inheritor.project_id and inheritor.project_id not in project_ids
        ),
        "alignments_with_unknown_endpoint": sum(
            1
            for alignment in alignments
            if (
                not alignment.from_entity.startswith("openkg:")
                and alignment.from_entity not in known_entities
            )
            or (
                not alignment.to_entity.startswith("openkg:")
                and alignment.to_entity not in known_entities
            )
        ),
        "project_item_count_mismatch": sum(
            1
            for project in projects
            if project.item_count != item_counts.get(project.entity_id, 0)
        ),
    }

    national_projects = [p for p in projects if p.level == "国家级"]
    national_items = [i for i in items if i.level == "国家级"]
    fields = {
        "projects_missing_required": _missing_required(projects, project_required),
        "items_missing_required": _missing_required(items, item_required),
        "inheritors_missing_required": _missing_required(inheritors, inheritor_required),
        "projects_missing_batch": sum(1 for p in projects if not p.batch),
        "projects_missing_batch_year": sum(1 for p in projects if not p.batch_year),
        "items_missing_batch": sum(1 for i in items if not i.batch),
        "items_missing_batch_year": sum(1 for i in items if not i.batch_year),
        "projects_missing_category": sum(1 for p in projects if not p.category),
        "items_missing_category": sum(1 for i in items if not i.category),
        "items_without_region": sum(
            1
            for i in items
            if not (i.province or i.city or i.county or i.town or i.protection_unit)
        ),
        "national_items_with_content": sum(
            1 for i in national_items if i.content.strip()
        ),
        "national_item_content_coverage": (
            round(
                sum(1 for i in national_items if i.content.strip())
                / len(national_items),
                4,
            )
            if national_items
            else 0.0
        ),
    }

    def _coverage(rows: list[ProjectEntity], expected: list[str]) -> dict[str, Any]:
        if not rows:
            return {"present": [], "missing": [], "counts": {}}
        present = sorted({row.batch for row in rows if row.batch}, key=batch_rank)
        counts = collections.Counter(row.batch for row in rows if row.batch)
        return {
            "present": present,
            "missing": [batch for batch in expected if batch not in present],
            "counts": {
                batch: counts[batch]
                for batch in sorted(counts, key=batch_rank)
            },
        }

    batch_coverage = {
        "national": _coverage(national_projects, _batch_sequence(5)),
        "provincial": _coverage(
            [p for p in projects if p.level == "省级"], _batch_sequence(7)
        ),
        "guangyuan": _coverage(
            [p for p in projects if p.entity_id.startswith("proj_gy_")],
            _batch_sequence(7),
        ),
        "hanzhong": _coverage(
            [p for p in projects if p.entity_id.startswith("proj_hz_")],
            _batch_sequence(5),
        ),
    }

    secondary_items = [item for item in items if item.source_quality == "secondary"]
    provenance = {
        "secondary_items": len(secondary_items),
        "secondary_missing_source_url": sum(
            1 for item in secondary_items if not item.source_url
        ),
        "secondary_missing_evidence": sum(
            1 for item in secondary_items if not item.evidence
        ),
        "secondary_missing_confidence": sum(
            1 for item in secondary_items if not item.confidence
        ),
        "secondary_missing_source_quality": sum(
            1 for item in secondary_items if item.source_quality != "secondary"
        ),
        "secondary_verify_items": sum(1 for item in secondary_items if item.verify),
        # 官方公告未公布明细、已显式标记 not_public 的条目不计为质量缺陷
        "secondary_not_public_items": sum(
            1 for item in secondary_items if item.verification_status == "not_public"
        ),
        "secondary_unverified_items": sum(
            1
            for item in secondary_items
            if item.verify and item.verification_status != "not_public"
        ),
        "alignments_missing_evidence": sum(1 for a in alignments if not a.evidence),
        "alignments_confidence_out_of_range": sum(
            1 for a in alignments if not 0.0 <= a.confidence <= 1.0
        ),
    }

    for name, value in {**primary_keys, **referential}.items():
        if value:
            errors.append(f"{name}={value}")
    for name in (
        "projects_missing_required",
        "items_missing_required",
        "inheritors_missing_required",
        "projects_missing_batch",
        "projects_missing_batch_year",
        "items_missing_batch",
        "items_missing_batch_year",
        "projects_missing_category",
        "items_missing_category",
        "items_without_region",
    ):
        if fields[name]:
            errors.append(f"{name}={fields[name]}")
    for name, coverage in batch_coverage.items():
        if coverage["missing"]:
            errors.append(f"{name}_missing_batches={','.join(coverage['missing'])}")
    for name in (
        "secondary_missing_source_url",
        "secondary_missing_evidence",
        "secondary_missing_confidence",
        "secondary_missing_source_quality",
        "alignments_missing_evidence",
        "alignments_confidence_out_of_range",
    ):
        if provenance[name]:
            errors.append(f"{name}={provenance[name]}")

    if provenance["secondary_unverified_items"]:
        warnings.append(
            f"{provenance['secondary_unverified_items']} 条补充层记录仍待核验（verify=true）"
        )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "primary_keys": primary_keys,
        "referential": referential,
        "fields": fields,
        "batch_coverage": batch_coverage,
        "provenance": provenance,
    }


def _fill_inheritor_regions(
    inheritors: list[InheritorEntity], projects: list[ProjectEntity]
) -> None:
    """用关联项目的地区回填缺失的传承人地区，并保留回填来源。

    只在一个项目仅对应唯一县/市时才回填到该层级，避免多地区项目造成错配。
    """
    by_id = {project.entity_id: project for project in projects}
    for person in inheritors:
        if person.region_source:
            continue
        if person.province or person.city or person.county:
            person.region_source = "ihchina"
            person.region_confidence = "high"
            continue
        project = by_id.get(person.project_id)
        if project is None:
            person.region_source = "missing"
            continue

        regions = [
            region
            for region in project.regions
            if region.get("province") or region.get("city") or region.get("county")
        ]
        if not regions:
            for unit in project.protection_units:
                info = parse_region_piece(unit)
                if info.province or info.city or info.county:
                    regions = [info.as_dict()]
                    break

        counties = {region.get("county") for region in regions if region.get("county")}
        cities = {region.get("city") for region in regions if region.get("city")}
        provinces = {region.get("province") for region in regions if region.get("province")}

        if len(counties) == 1:
            chosen = next(region for region in regions if region.get("county"))
            person.county = chosen.get("county", "")
            person.city = chosen.get("city", "")
            person.province = chosen.get("province", "")
            person.region_confidence = "medium"
        elif len(cities) == 1:
            chosen = next(region for region in regions if region.get("city"))
            person.city = chosen.get("city", "")
            person.province = chosen.get("province", "")
            person.region_confidence = "medium"
        elif len(provinces) == 1:
            person.province = next(iter(provinces))
            person.region_confidence = "low"
        else:
            person.region_source = "missing"
            continue

        if not person.region_raw:
            parts = [person.province, person.city, person.county]
            person.region_raw = "".join(part for part in parts if part)
        person.region_source = "project_backfill"


def _apply_geo(
    projects: list[ProjectEntity],
    items: list[ProjectItemEntity],
    inheritors: list[InheritorEntity],
) -> None:
    """为项目/子项/传承人补充行政区近似坐标与蜀道线路归属。"""
    rank = {"county": 3, "city": 2, "province": 1}
    scope_rank = {"county": 4, "name_county": 3, "name": 2, "city": 1, "": 0}
    by_project: dict[str, list[ProjectItemEntity]] = collections.defaultdict(list)

    for item in items:
        canonical_county = CANONICAL_COUNTIES.get(item.county)
        if canonical_county:
            item.county = canonical_county
            item.region_source = "canonical_name"
        if not item.county:
            inferred = _infer_county(item)
            if inferred:
                item.county = inferred
                item.region_source = "protection_unit"
        point = coordinate(item.province, item.city, item.county)
        if point:
            item.latitude, item.longitude, item.coord_level = point
            item.coord_source = COORD_SOURCE
        item.shudao_lines, item.shudao_scope = shudao_match(
            item.province, item.city, item.county, item.name
        )
        by_project[item.project_id].append(item)

    for project in projects:
        related = by_project.get(project.entity_id, [])
        best: ProjectItemEntity | None = None
        for item in related:
            if item.latitude is None:
                continue
            if best is None or rank.get(item.coord_level, 0) > rank.get(best.coord_level, 0):
                best = item
        if best is not None:
            project.latitude = best.latitude
            project.longitude = best.longitude
            project.coord_level = best.coord_level
            project.coord_source = COORD_SOURCE
        lines: list[str] = []
        scope = ""
        for item in related:
            for line in item.shudao_lines:
                if line not in lines:
                    lines.append(line)
            if scope_rank.get(item.shudao_scope, 0) > scope_rank.get(scope, 0):
                scope = item.shudao_scope
        project.shudao_lines = lines
        project.shudao_scope = scope if lines else ""

    for inheritor in inheritors:
        point = coordinate(inheritor.province, inheritor.city, inheritor.county)
        if point:
            inheritor.latitude, inheritor.longitude, inheritor.coord_level = point
            inheritor.coord_source = COORD_SOURCE


def run_clean(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or load_settings()
    processed = settings.processed_dir
    out_dir = processed / CLEAN_DIRNAME

    national_rows = _read_jsonl(processed / "ihchina_projects" / "projects.jsonl")
    inheritor_rows = _read_jsonl(processed / "ihchina_inheritors" / "inheritors.jsonl")
    sichuan_rows = _read_jsonl(processed / "scgov_provincial" / "projects.jsonl")
    guangyuan_rows = _read_jsonl(processed / "guangyuan_municipal" / "projects.jsonl")
    hanzhong_rows = _read_jsonl(processed / "hanzhong_municipal" / "projects.jsonl")
    openkg_nodes = _read_jsonl(processed / "openkg" / "nodes.jsonl")

    # 补充层：非官方/二手渠道整理，逐条带 source_url/evidence/confidence，
    # 只追加到官方主层之后参与聚合，不覆盖官方字段。
    sichuan_supp = _read_jsonl(
        processed / "scgov_provincial" / "supplementary_projects.jsonl"
    )
    guangyuan_supp = _read_jsonl(
        processed / "guangyuan_municipal" / "supplementary_projects.jsonl"
    )

    national_projects, national_items = build_national_projects(national_rows)
    sichuan_projects, sichuan_items = build_regional_projects(
        [*sichuan_rows, *sichuan_supp],
        source_id="scgov_provincial",
        level="省级",
        id_prefix="proj_sc",
        default_province="四川省",
        default_city="",
    )
    guangyuan_projects, guangyuan_items = build_regional_projects(
        [*guangyuan_rows, *guangyuan_supp],
        source_id="guangyuan_municipal",
        level="市级",
        id_prefix="proj_gy",
        default_province="四川省",
        default_city="广元市",
    )
    hanzhong_projects, hanzhong_items = build_regional_projects(
        hanzhong_rows,
        source_id="hanzhong_municipal",
        level="市级",
        id_prefix="proj_hz",
        default_province="陕西省",
        default_city="汉中市",
    )

    projects_by_code = {
        norm_code(project.code): project
        for project in national_projects
        if norm_code(project.code)
    }
    projects_by_name = build_project_name_index(national_projects)

    inheritors, inheritors_by_num = build_inheritors(
        inheritor_rows, projects_by_code, projects_by_name
    )

    national_index = NameIndex(national_projects)
    provincial_index = NameIndex(sichuan_projects)

    provincial_alignments, provincial_stats = align_projects(
        sichuan_projects, national_index, confidence_exact=0.9, confidence_alias=0.8
    )
    municipal_to_provincial, municipal_prov_stats = align_projects(
        guangyuan_projects, provincial_index, confidence_exact=0.9, confidence_alias=0.8
    )
    municipal_to_national, municipal_nat_stats = align_projects(
        guangyuan_projects, national_index, confidence_exact=0.85, confidence_alias=0.75
    )
    hanzhong_to_national, hanzhong_nat_stats = align_projects(
        hanzhong_projects, national_index, confidence_exact=0.85, confidence_alias=0.75
    )
    openkg_alignments, openkg_stats = align_openkg(
        openkg_nodes, projects_by_code, inheritors_by_num
    )

    # 去掉省市级项目到国家级的重复对齐（同一对实体只保留最高置信度）
    alignments: dict[tuple[str, str], Alignment] = {}
    for alignment in [
        *provincial_alignments,
        *municipal_to_provincial,
        *municipal_to_national,
        *hanzhong_to_national,
        *openkg_alignments,
    ]:
        key = (alignment.from_entity, alignment.to_entity)
        current = alignments.get(key)
        if current is None or alignment.confidence > current.confidence:
            alignments[key] = alignment

    all_projects = [
        *national_projects,
        *sichuan_projects,
        *guangyuan_projects,
        *hanzhong_projects,
    ]
    all_items = [*national_items, *sichuan_items, *guangyuan_items, *hanzhong_items]

    _fill_inheritor_regions(inheritors, all_projects)
    # 人工核验的县区回填：仅在公开页面明确写出申报地区时生效
    region_overrides = load_region_overrides(
        processed / "manual_regions" / "regions.jsonl"
    )
    region_filled = apply_region_overrides(all_items, region_overrides)

    _apply_geo(all_projects, all_items, inheritors)

    content_records: list[dict] = []
    for content_source in (
        "shudao_content",
        "shaanxi_sxfycc_content",
        "guangyuan_wglj_content",
        "guangyuan_news_content",
        "gy_manual_content",
    ):
        content_records.extend(
            load_content_records(processed / content_source / "contents.jsonl")
        )
    content_stats = enrich_content(all_items, national_items, content_records)

    # 线路节点层：人工核验的关隘/驿铺/栈道段/古柏群/渡口，生成线路段与项目关联
    node_rows = load_line_nodes(processed / "shudao_nodes" / "nodes.jsonl")
    line_graph = build_line_graph(all_items, node_rows)
    _write_jsonl(
        out_dir / "line_nodes.jsonl", (node.model_dump() for node in line_graph["nodes"])
    )
    _write_jsonl(
        out_dir / "line_segments.jsonl",
        (segment.model_dump() for segment in line_graph["segments"]),
    )
    _write_jsonl(
        out_dir / "project_node_links.jsonl",
        (link.model_dump() for link in line_graph["links"]),
    )

    linked = {alignment.from_entity for alignment in alignments.values()}
    for project in national_projects:
        project.hierarchy_status = "national"
    for project in [*sichuan_projects, *guangyuan_projects, *hanzhong_projects]:
        project.hierarchy_status = (
            "upper_linked" if project.entity_id in linked else "local_only"
        )

    _write_jsonl(out_dir / "projects.jsonl", (p.model_dump() for p in all_projects))
    _write_jsonl(out_dir / "project_items.jsonl", (i.model_dump() for i in all_items))
    _write_jsonl(out_dir / "inheritors.jsonl", (i.model_dump() for i in inheritors))
    _write_jsonl(out_dir / "alignments.jsonl", (a.model_dump() for a in alignments.values()))

    unit_only = sum(
        1 for item in all_items if item.all_regions and not (item.city or item.county or item.town)
    )
    with_county = sum(1 for item in all_items if item.county)
    with_city = sum(1 for item in all_items if item.city)
    without_region = sum(1 for item in all_items if not item.all_regions)

    supplementary_items = [item for item in all_items if item.source_quality == "secondary"]
    supplementary_projects = [
        project for project in all_projects if project.source_quality in {"secondary", "mixed"}
    ]
    supplementary_confidence = collections.Counter(
        item.confidence for item in supplementary_items
    )
    geo_items = [item for item in all_items if item.latitude is not None]
    geo_levels = collections.Counter(item.coord_level for item in geo_items)
    shudao_items = [item for item in all_items if item.shudao_lines]
    geo = {
        "source": COORD_SOURCE,
        "items_with_coordinate": len(geo_items),
        "coordinate_coverage": round(len(geo_items) / len(all_items), 4) if all_items else 0.0,
        "levels": dict(sorted(geo_levels.items())),
        "shudao_items": len(shudao_items),
        "shudao_projects": sum(1 for project in all_projects if project.shudao_lines),
        "shudao_scope_distribution": dict(
            sorted(collections.Counter(item.shudao_scope for item in shudao_items).items())
        ),
        "line_distribution": dict(
            sorted(
                collections.Counter(
                    line for item in shudao_items for line in item.shudao_lines
                ).items()
            )
        ),
    }

    report = {
        "generated_at": utcnow(),
        "counts": {
            "projects": len(all_projects),
            "projects_national": len(national_projects),
            "projects_provincial": len(sichuan_projects),
            "projects_municipal": len(guangyuan_projects) + len(hanzhong_projects),
            "projects_municipal_guangyuan": len(guangyuan_projects),
            "projects_municipal_hanzhong": len(hanzhong_projects),
            "project_items": len(all_items),
            "project_items_national": len(national_items),
            "project_items_provincial": len(sichuan_items),
            "project_items_municipal": len(guangyuan_items) + len(hanzhong_items),
            "project_items_municipal_guangyuan": len(guangyuan_items),
            "project_items_municipal_hanzhong": len(hanzhong_items),
            "inheritors": len(inheritors),
            "alignments": len(alignments),
        },
        "supplementary": {
            "source_rows_sichuan": len(sichuan_supp),
            "source_rows_guangyuan": len(guangyuan_supp),
            "items": len(supplementary_items),
            "items_sichuan": sum(
                1
                for item in supplementary_items
                if item.source_id == "scgov_provincial_supplement"
            ),
            "items_guangyuan": sum(
                1
                for item in supplementary_items
                if item.source_id == "guangyuan_municipal_supplement"
            ),
            "projects": len(supplementary_projects),
            "projects_secondary_only": sum(
                1 for project in supplementary_projects if project.source_quality == "secondary"
            ),
            "projects_merged_with_official": sum(
                1 for project in supplementary_projects if project.source_quality == "mixed"
            ),
            "verify_items": sum(1 for item in supplementary_items if item.verify),
            "confidence": dict(sorted(supplementary_confidence.items())),
        },
        "duplicates": {
            "ihchina_project_same_name_groups": _same_name_groups(
                [_display(row.get("title", "")) for row in national_rows]
            ),
            "ihchina_inheritor_same_name_groups": _same_name_groups(
                [_display(row.get("title", "")) for row in inheritor_rows]
            ),
            "inheritors_deduplicated": len(inheritor_rows) - len(inheritors),
        },
        "alignment": {
            "provincial_to_national": provincial_stats,
            "municipal_to_provincial": municipal_prov_stats,
            "municipal_to_national": municipal_nat_stats,
            "hanzhong_to_national": hanzhong_nat_stats,
            "openkg": openkg_stats,
        },
        "region": {
            "with_city": with_city,
            "with_county": with_county,
            "unit_only": unit_only,
            "without_region": without_region,
        },
        "geo": geo,
        "content": content_stats,
        "line_graph": line_graph["stats"],
        "region_overrides": {
            "loaded": len(region_overrides),
            "applied": region_filled,
        },
        "hierarchy": dict(
            sorted(
                collections.Counter(
                    f"{project.level}:{project.hierarchy_status}"
                    for project in all_projects
                ).items()
            )
        ),
        "integrity": _audit_integrity(
            all_projects, all_items, inheritors, list(alignments.values())
        ),
        "outputs": {
            "projects": str(out_dir / "projects.jsonl"),
            "project_items": str(out_dir / "project_items.jsonl"),
            "inheritors": str(out_dir / "inheritors.jsonl"),
            "alignments": str(out_dir / "alignments.jsonl"),
            "line_nodes": str(out_dir / "line_nodes.jsonl"),
            "line_segments": str(out_dir / "line_segments.jsonl"),
            "project_node_links": str(out_dir / "project_node_links.jsonl"),
        },
    }
    (out_dir / "clean_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def _same_name_groups(names: list[str]) -> int:
    counter = collections.Counter(name for name in names if name)
    return sum(1 for count in counter.values() if count > 1)
