"""蜀道走廊项目正文补充层。

正文来源分两类：

1. 同项目国家级正文复用：省/市级项目与国家级项目指向同一项目时，
   复用 ihchina 官方正文（按项目名 + 市/县一致性校验，避免把同名不同地的
   项目正文串用）。
2. 公开补充源：四川省情网《四川非遗》文章、广元市档案馆民俗文化展览等，
   按项目专名命中文章标题或正文开头后写入，并保留来源 URL 与置信度；
3. 人工核验摘录：无法自动采集的项目，由人工检索公开网页后按项目全名绑定，
   记录 ``match_project``、``evidence`` 与 ``publisher``，直接写入不再走名称匹配。

补充只写入 ``content`` 及 ``content_source/content_url/content_confidence``，
不覆盖已有正文，也不改动官方名录字段。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

from ..normalize.text import normalize_width
from .entities import ProjectItemEntity

# 过宽的门类/项目名，单独出现不能证明是同一个项目，禁止用于正文匹配
GENERIC_KEYS = {
    "龙舞", "狮舞", "木雕", "石雕", "剪纸", "灯戏", "灯舞", "傩戏", "草编", "竹编",
    "川剧", "汉剧", "羌年", "豫剧", "端公戏", "薅草锣鼓", "火腿制作技艺",
    "中医正骨疗法", "蒸馏酒传统酿造技艺", "毛笔制作技艺", "皮影戏", "花灯",
    "山歌", "民歌", "号子", "锣鼓", "唢呐", "刺绣", "年画", "造纸技艺",
    "制茶技艺", "传统技艺", "民间文学", "传统音乐", "传统舞蹈", "传统戏剧",
    "曲艺", "传统美术", "传统医药", "民俗", "传说", "故事",
}

_MAX_CONTENT = 4000

# 项目名末尾的工艺类后缀，去掉后可提高“制作技艺/制作工艺”等异写的匹配率
_CRAFT_SUFFIXES = (
    "传统制作技艺", "传统酿造技艺", "生产传统技艺", "制作技艺", "制作工艺",
    "传统工艺", "传统技艺", "技艺", "工艺", "刺绣",
)

# 行政区通名，用于提取地名核心（广元市 -> 广元，北川羌族自治县 -> 北川）
_ADMIN_SUFFIXES = (
    "羌族自治县", "土家族苗族自治县", "自治县", "自治州", "市辖区",
    "区", "县", "市", "旗",
)


def _text(value: str) -> str:
    return re.sub(r"\s+", "", normalize_width(value or "")).replace("(", "（").replace(")", "）")


def specific_keys(name: str) -> set[str]:
    """提取可用于匹配的项目专名。

    带括号的项目取括号内的具体子项名（如“民间绣活（麻柳刺绣）”取“麻柳刺绣”），
    并按顿号/逗号拆开；不带括号的项目直接使用全名。过于宽泛的词会被过滤。
    """
    text = _text(name)
    inner = re.findall(r"（([^（）]+)）", text)
    keys: set[str] = set()
    if inner:
        for chunk in inner:
            for part in re.split(r"[、，,；;]", chunk):
                part = part.strip()
                if len(part) >= 4 and part not in GENERIC_KEYS:
                    keys.add(part)
        if not keys:
            base = re.sub(r"（[^（）]*）", "", text)
            if len(base) >= 4 and base not in GENERIC_KEYS:
                keys.add(base)
    else:
        if len(text) >= 3 and text not in GENERIC_KEYS:
            keys.add(text)
    for key in list(keys):
        for suffix in _CRAFT_SUFFIXES:
            if key.endswith(suffix) and len(key) - len(suffix) >= 4:
                core = key[: -len(suffix)].rstrip("及")
                if len(core) >= 4 and core not in GENERIC_KEYS:
                    keys.add(core)
            if key.endswith("及") and len(key) >= 5:
                keys.add(key[:-1])
            if key.endswith("戏") and len(key) >= 5:
                keys.add(key[:-1])
    return keys


def _place_cores(item: ProjectItemEntity) -> set[str]:
    cores: set[str] = set()
    for value in (item.city, item.county):
        core = value or ""
        for suffix in _ADMIN_SUFFIXES:
            if core.endswith(suffix):
                core = core[: -len(suffix)]
                break
        if len(core) >= 2:
            cores.add(core)
    return cores


def _is_umbrella(name: str) -> bool:
    inner = re.findall(r"（([^（）]+)）", _text(name))
    return any(len(re.split(r"[、，,；;]", chunk)) >= 2 for chunk in inner)


def _place_aliases(item: ProjectItemEntity) -> list[str]:
    """项目的行政区候选写法，县区优先、地市兜底（洋县→洋县；城固县→城固县、城固）。"""
    aliases: list[str] = []
    for value in (item.county, item.city):
        if not value or value in aliases:
            continue
        aliases.append(value)
        core = value
        for suffix in _ADMIN_SUFFIXES:
            if core.endswith(suffix):
                core = core[: -len(suffix)]
                break
        if len(core) >= 2 and core not in aliases:
            aliases.append(core)
    return aliases


def _geo_keys(item: ProjectItemEntity) -> set[str]:
    return {value for value in (item.city, item.county) if value}


def load_content_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records: list[dict] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def _propagate_national(
    targets: list[ProjectItemEntity], national_items: list[ProjectItemEntity]
) -> int:
    """复用同项目国家级正文，要求市/县一致；专名足够具体时允许同省兜底。"""
    national = [item for item in national_items if item.content.strip()]
    index: dict[str, list[ProjectItemEntity]] = defaultdict(list)
    for item in national:
        for key in specific_keys(item.name):
            index[key].append(item)

    count = 0
    for item in targets:
        if item.content.strip():
            continue
        best: tuple[tuple[int, int], ProjectItemEntity] | None = None
        for key in specific_keys(item.name):
            for source in index.get(key, []):
                if item.province and source.province and item.province != source.province:
                    continue
                overlap = _geo_keys(item) & _geo_keys(source)
                if not overlap:
                    continue
                score = (1 if item.county and item.county in overlap else 0, len(key))
                if best is None or score > best[0]:
                    best = (score, source)
        if best is None:
            continue
        source = best[1]
        item.content = source.content[:_MAX_CONTENT]
        item.content_source = "ihchina_national"
        item.content_url = f"https://www.ihchina.cn/project_details/{source.source_key}/"
        item.content_confidence = "high"
        count += 1
    return count


def _assign_external(
    targets: list[ProjectItemEntity],
    records: list[dict],
    place_provinces: dict[str, set[str]] | None = None,
) -> dict[str, int]:
    """把公开补充源文章按项目专名匹配到仍缺正文的走廊项目。

    - 带 ``match_project`` 的人工核验记录直接按项目全名绑定，不再走名称启发式；
    - 仅接受专名出现在文章标题、或出现在正文开头 300 字内的匹配；
    - 组合项目名（括号内有多个申报子项）还要求文章提到该项目所在市/县，
      避免把“巴中皮影戏”的正文写到广元剑阁的同组项目上；
    - 一篇文章只补充一个项目，避免同一段概述被复制到多个项目。
    """
    place_provinces = place_provinces or {}
    # 自动匹配要求正文 ≥120 字；人工核验记录来源页已确认项目，
    # 短简介（≥80 字）同样可用，避免丢失冷门项目的官方说明。
    usable = [
        record
        for record in records
        if record.get("source_url")
        and (
            len(record.get("content", "") or "") >= 120
            or (
                bool(record.get("match_project"))
                and len(record.get("content", "") or "") >= 80
            )
        )
    ]
    filled: Counter[str] = Counter()
    used_items: set[int] = set()
    used_records: set[int] = set()

    # 人工核验摘录：来源页已确认项目与地区，按项目全名直接绑定，
    # 允许同一项目在省/市两级名录中的重复行共用同一段公开简介。
    items_by_name: dict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(targets):
        if not item.content.strip():
            items_by_name[_text(item.name)].append(index)
    for record_index, record in enumerate(usable):
        project = _text(str(record.get("match_project", "") or ""))
        if not project:
            continue
        project_names = [project]
        for alias in record.get("match_aliases", []) or []:
            alias = _text(str(alias))
            if alias and alias not in project_names:
                project_names.append(alias)
        targets_for_project = [
            index
            for name in project_names
            for index in items_by_name.get(name, [])
        ]
        targets_for_project = list(dict.fromkeys(targets_for_project))
        if not targets_for_project:
            continue
        record_region = str(record.get("region", "") or "")
        content = record["content"]
        declared = str(record.get("confidence", "") or "")
        confidence = declared if declared in {"high", "medium", "low"} else (
            "low" if len(content) < 200 else "high" if len(content) >= 400 else "medium"
        )
        for item_index in targets_for_project:
            item = targets[item_index]
            if item_index in used_items:
                continue
            if record_region and item.city and item.city != record_region:
                continue
            item.content = content[:_MAX_CONTENT]
            item.content_source = str(record.get("source", ""))
            item.content_url = str(record.get("source_url", ""))
            item.content_confidence = confidence
            used_items.add(item_index)
            filled[item.content_source] += 1
        used_records.add(record_index)
    record_provinces: list[set[str]] = []
    for record in usable:
        head = (record.get("content", "") or "")[:150]
        mentioned = {
            place for place in place_provinces if place and place in head
        }
        record_provinces.append(
            {
                province
                for place in mentioned
                for province in place_provinces.get(place, set())
            }
        )
    candidates: list[tuple[tuple[int, int, int], int, int]] = []
    empty_indices = [
        index
        for index, item in enumerate(targets)
        if not item.content.strip() and index not in used_items
    ]
    for item_index in empty_indices:
        item = targets[item_index]
        keys = specific_keys(item.name)
        if not keys:
            continue
        umbrella = _is_umbrella(item.name)
        places = _place_cores(item)
        for record_index, record in enumerate(usable):
            if record_index in used_records:
                continue
            title = _text(record.get("title", ""))
            content = record.get("content", "") or ""
            record_region = str(record.get("region", "") or "")
            if record_region and item.city and item.city != record_region:
                continue
            provinces = record_provinces[record_index]
            if provinces and item.province and item.province not in provinces:
                continue
            if (
                umbrella
                and places
                and not record_region
                and not any(place in content for place in places)
            ):
                continue
            # 来源未标注地区时，要求标题、申报单位或正文出现项目所在县区（或地市）名，
            # 避免把“华州竹编”“岚皋神仙豆腐”等同名外地区项目写进来；
            # 标题与项目全名完全一致时视为同一项目，不再要求额外地名佐证。
            if not record_region and title != _text(item.name):
                aliases = _place_aliases(item)
                if aliases and not any(
                    alias in title
                    or alias in (record.get("declaration_unit", "") or "")
                    or alias in content
                    for alias in aliases
                ):
                    continue
            for key in keys:
                if key in title:
                    score, position = 3, 0
                else:
                    position = content.find(key)
                    if position < 0 or position >= 300:
                        continue
                    score = 2 if content.count(key) >= 2 else 1
                if score < 2:
                    continue
                rank = (score, len(key), -position, -record_index, -item_index)
                candidates.append((rank, item_index, record_index))

    candidates.sort(reverse=True)
    for rank, item_index, record_index in candidates:
        if item_index in used_items or record_index in used_records:
            continue
        record = usable[record_index]
        item = targets[item_index]
        item.content = record["content"][:_MAX_CONTENT]
        item.content_source = str(record.get("source", ""))
        item.content_url = str(record.get("source_url", ""))
        text = record["content"]
        if len(text) < 200:
            item.content_confidence = "low"
        elif rank[0] == 3 and len(text) >= 400:
            item.content_confidence = "high"
        else:
            item.content_confidence = "medium"
        used_items.add(item_index)
        used_records.add(record_index)
        filled[item.content_source] += 1
    return dict(filled)


def enrich_content(
    items: Iterable[ProjectItemEntity],
    national_items: list[ProjectItemEntity],
    records: list[dict],
) -> dict:
    """为蜀道走廊项目补充正文，返回补充统计。"""
    targets = [item for item in items if item.shudao_lines]
    all_items = list(items)
    place_provinces: dict[str, set[str]] = defaultdict(set)
    for item in all_items:
        if not item.province:
            continue
        province_core = item.province
        for suffix in ("省", "市", "自治区"):
            if province_core.endswith(suffix):
                province_core = province_core[: -len(suffix)]
                break
        for place in (item.province, province_core, item.city, item.county):
            if place and len(place) >= 2:
                place_provinces[place].add(item.province)
        for place in (item.city, item.county):
            core = place or ""
            for suffix in _ADMIN_SUFFIXES:
                if core.endswith(suffix):
                    core = core[: -len(suffix)]
                    break
            if len(core) >= 2:
                place_provinces[core].add(item.province)
    before = sum(1 for item in targets if item.content.strip())
    national_count = _propagate_national(targets, national_items)
    external = _assign_external(targets, records, dict(place_provinces))
    after = sum(1 for item in targets if item.content.strip())
    by_source = Counter(item.content_source for item in targets if item.content.strip())
    by_level = Counter(item.level for item in targets if item.content.strip())
    by_line: Counter[str] = Counter()
    for item in targets:
        if item.content.strip():
            for line in item.shudao_lines:
                by_line[line] += 1
    return {
        "corridor_items": len(targets),
        "before_with_content": before,
        "after_with_content": after,
        "national_reuse": national_count,
        "external_filled": external,
        "by_source": dict(sorted(by_source.items())),
        "by_level": dict(sorted(by_level.items())),
        "by_line": dict(sorted(by_line.items())),
    }
