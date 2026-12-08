"""行政区中心点与蜀道线路归属。

坐标来自公开的阿里云 DataV.GeoAtlas 行政区划中心点（``config/geo_centroids.json``），
只表示项目所在区县的近似位置，不是项目实际点位。

蜀道线路归属按公开线路走向整理：金牛道、米仓道、阴平道、荔枝道，
以区县为单位标注，名称中含线路关键词时优先按名称判断。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ..config import ROOT

GEO_PATH = ROOT / "config" / "geo_centroids.json"
COORD_SOURCE = "datav_geoatlas"

SHUDAO_LINE_COUNTIES: dict[str, set[str]] = {
    "金牛道": {
        "金牛区", "旌阳区", "罗江区", "涪城区", "游仙区", "梓潼县",
        "剑阁县", "昭化区", "利州区", "朝天区", "宁强县", "勉县",
    },
    "米仓道": {"南江县", "巴州区", "通江县", "旺苍县", "南郑区"},
    "阴平道": {"青川县", "平武县", "江油市", "文县", "武都区"},
    "荔枝道": {"通川区", "达川区", "宣汉县", "万源市", "镇巴县", "西乡县"},
}

# 市域主线路：仅当项目只精确到市、且名称无法进一步定位时使用。
SHUDAO_CITY_PRIMARY: dict[str, str] = {
    "广元市": "金牛道",
    "汉中市": "金牛道",
    "巴中市": "米仓道",
    "达州市": "荔枝道",
    "绵阳市": "金牛道",
    "德阳市": "金牛道",
    "陇南市": "阴平道",
}
SHUDAO_CORRIDOR_CITIES = set(SHUDAO_CITY_PRIMARY)

# 强关键词可独立判定线路；弱关键词需结合所在市域，避免“合江荔枝”等误判。
SHUDAO_NAME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "金牛道": ("剑门", "翠云廊", "昭化", "千佛崖", "明月峡"),
    "米仓道": ("米仓",),
    "阴平道": ("阴平",),
    "荔枝道": ("荔枝道",),
}
SHUDAO_WEAK_KEYWORDS: dict[str, tuple[str, ...]] = {
    "荔枝道": ("荔枝",),
}

SHUDAO_PROVINCES = {"四川省", "陕西省", "甘肃省", "重庆市"}


@lru_cache(maxsize=1)
def _centroids() -> dict:
    if not GEO_PATH.exists():
        return {}
    return json.loads(GEO_PATH.read_text(encoding="utf-8"))


def _pick(entry: dict | None) -> tuple[float, float] | None:
    if not entry:
        return None
    point = entry.get("coordinate")
    if not isinstance(point, list) or len(point) != 2:
        return None
    return round(float(point[1]), 6), round(float(point[0]), 6)


def coordinate(
    province: str = "", city: str = "", county: str = ""
) -> tuple[float, float, str] | None:
    """返回 ``(纬度, 经度, 精度层级)``，精度为 county/city/province。"""
    data = _centroids()
    if not data:
        return None
    provinces = data.get("provinces", {})
    cities = data.get("cities", {})
    counties = data.get("counties", {})
    county_index = data.get("county_index", {})

    if county and county not in {"市", "县", "区"}:
        if province and city:
            point = _pick(counties.get(f"{province}|{city}|{county}"))
            if point:
                return (*point, "county")
        if province:
            point = _pick(county_index.get(f"{province}|{county}"))
            if point:
                return (*point, "county")
        if not province:
            matches = [
                value for key, value in county_index.items() if key.endswith(f"|{county}")
            ]
            if len(matches) == 1:
                point = _pick(matches[0])
                if point:
                    return (*point, "county")

    if province and city:
        point = _pick(cities.get(f"{province}|{city}"))
        if point:
            return (*point, "city")
    if not province and city:
        matches = [value for key, value in cities.items() if key.endswith(f"|{city}")]
        if len(matches) == 1:
            point = _pick(matches[0])
            if point:
                return (*point, "city")
    if province:
        point = _pick(provinces.get(province))
        if point:
            return (*point, "province")
    return None


def _county_shorthand(county: str) -> str:
    """区县名的可匹配简称：剑阁县 -> 剑阁；勉县/文县保留全称避免过短。"""
    if len(county) >= 3 and county[-1] in "县区市":
        return county[:-1]
    return county


def shudao_match(
    province: str = "", city: str = "", county: str = "", name: str = ""
) -> tuple[list[str], str]:
    """判断项目所属蜀道线路，返回 ``(线路列表, 判定粒度)``。

    判定粒度依次为 ``county``（区县精确）、``name_county``（名称含区县）、
    ``name``（名称含线路关键词）、``city``（市域主线路）。非蜀道省份返回空。
    """
    if province and province not in SHUDAO_PROVINCES:
        return [], ""

    # 1. 区县精确匹配
    if county:
        lines = [
            line for line, names in SHUDAO_LINE_COUNTIES.items() if county in names
        ]
        if lines:
            return sorted(lines, key=list(SHUDAO_LINE_COUNTIES).index), "county"

    # 2. 名称中出现走廊区县名（解决只到市级、但子项名含区县的情况）
    if name:
        hits: set[str] = set()
        for line, names in SHUDAO_LINE_COUNTIES.items():
            for item_county in names:
                short = _county_shorthand(item_county)
                if len(short) >= 2 and short in name:
                    hits.add(line)
                    break
        if hits:
            ordered = [line for line in SHUDAO_LINE_COUNTIES if line in hits]
            return ordered, "name_county"

    # 3. 名称关键词；弱关键词必须有市域/区县线索，避免跨区域误判
    keyword_lines: list[str] = []
    for line, keywords in SHUDAO_NAME_KEYWORDS.items():
        if any(keyword in (name or "") for keyword in keywords):
            keyword_lines.append(line)
    if not keyword_lines:
        for line, keywords in SHUDAO_WEAK_KEYWORDS.items():
            if city in SHUDAO_CORRIDOR_CITIES and any(
                keyword in (name or "") for keyword in keywords
            ):
                keyword_lines.append(line)
    if keyword_lines:
        return (
            [line for line in SHUDAO_LINE_COUNTIES if line in keyword_lines],
            "name",
        )

    # 4. 市域主线路兜底（只到市级的国家级/省级项目）
    primary = SHUDAO_CITY_PRIMARY.get(city)
    if primary:
        return [primary], "city"
    return [], ""


def shudao_lines(
    province: str = "", city: str = "", county: str = "", name: str = ""
) -> list[str]:
    """判断项目所属蜀道线路，返回按固定顺序排列的线路列表。"""
    return shudao_match(province, city, county, name)[0]


def lines_by_county() -> dict[str, list[str]]:
    """区县到线路的展开索引，供报告统计使用。"""
    result: dict[str, list[str]] = {}
    for line, names in SHUDAO_LINE_COUNTIES.items():
        for name in names:
            result.setdefault(name, []).append(line)
    return result


def geo_file() -> Path:
    return GEO_PATH
