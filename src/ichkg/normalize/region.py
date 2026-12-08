"""行政区划与申报单位解析。

名录数据里的“申报地区或单位”字段粒度混杂：既有省/市/县完整层级，
也有保护单位（文化馆、博物馆、公司），还有 PDF 折行导致的残缺片段。
本模块负责把单个片段拆成 province/city/county/town/protection_unit。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .text import normalize_width

PROVINCES = [
    "北京市", "天津市", "上海市", "重庆市",
    "河北省", "山西省", "辽宁省", "吉林省", "黑龙江省",
    "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省",
    "河南省", "湖北省", "湖南省", "广东省", "海南省",
    "四川省", "贵州省", "云南省", "陕西省", "甘肃省", "青海省", "台湾省",
    "内蒙古自治区", "广西壮族自治区", "西藏自治区",
    "宁夏回族自治区", "新疆维吾尔自治区",
    "香港特别行政区", "澳门特别行政区",
]

# 简称 -> 全称，用于无“省/自治区”后缀的写法
PROVINCE_ALIASES = {
    "北京": "北京市", "天津": "天津市", "上海": "上海市", "重庆": "重庆市",
    "河北": "河北省", "山西": "山西省", "辽宁": "辽宁省", "吉林": "吉林省",
    "黑龙江": "黑龙江省", "江苏": "江苏省", "浙江": "浙江省", "安徽": "安徽省",
    "福建": "福建省", "江西": "江西省", "山东": "山东省", "河南": "河南省",
    "湖北": "湖北省", "湖南": "湖南省", "广东": "广东省", "海南": "海南省",
    "四川": "四川省", "贵州": "贵州省", "云南": "云南省", "陕西": "陕西省",
    "甘肃": "甘肃省", "青海": "青海省", "台湾": "台湾省",
    "内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区",
}

MUNICIPALITIES = {"北京市", "天津市", "上海市", "重庆市"}

ORG_KEYWORDS = (
    "文化馆", "保护中心", "非遗", "博物馆", "研究院", "研究所", "图书馆",
    "学校", "小学", "中学", "大学", "学院", "公司", "协会", "学会",
    "联合会", "委员会", "研究会", "管理局", "文旅局", "文化局", "医院",
    "中心", "馆", "局", "院", "团", "社", "厂", "店", "坊", "所",
    "站", "基地", "园区", "景区", "集团", "办事处", "政府",
    "厅", "部", "委", "办", "署", "处",
)

_ORG_TAIL_KEYWORDS = (
    "委员会", "研究院", "研究所", "管理局", "保护中心", "服务中心",
    "文化馆", "图书馆", "博物馆", "中心", "协会", "学会", "联合会",
)

_DASH_TOKENS = {"", "—", "-", "–", "－", "~", "～", "·", "……", "…"}

# 机构名前缀需用多字词匹配，避免把“大厂回族自治县”“团风县”等地名误切
_ORG_PREFIXES = (
    "非物质文化遗产保护中心", "群众艺术馆", "文化艺术馆", "艺术馆", "文化馆",
    "博物馆", "图书馆", "纪念馆", "档案馆", "展览馆", "非遗保护中心",
    "保护中心", "服务中心", "文化中心", "研究院", "研究所", "研究会",
    "管理局", "文旅局", "文化局", "文体局", "委员会", "办事处",
    "有限公司", "公司", "集团", "协会", "学会", "联合会",
)

# 历史区名与名录常见误写，按市级作用域修正；避免把内江/乐山的“市中区”误改。
COUNTY_ALIASES: dict[str, dict[str, str]] = {
    "广元市": {"市中区": "利州区", "苍江县": "苍溪县"},
}

# 名录只写到乡镇、未给区县时的回填表，仅覆盖已确认的走廊乡镇。
TOWN_COUNTIES: dict[str, dict[str, str]] = {
    "广元市": {"宝轮镇": "利州区"},
}

# “革命老区”“老区建设促进会”不是行政区，遇到时保留为protection_unit。
_NON_ADMIN_AREA_SUFFIXES = ("老区",)

_PROVINCE_PATTERNS = sorted(
    [(name, name) for name in PROVINCES]
    + [(alias, full) for alias, full in PROVINCE_ALIASES.items()],
    key=lambda item: len(item[0]),
    reverse=True,
)


@dataclass
class RegionInfo:
    """单个申报地区/单位片段的结构化结果。"""

    raw: str = ""
    province: str = ""
    city: str = ""
    county: str = ""
    town: str = ""
    protection_unit: str = ""
    level: str = ""

    @property
    def admin_text(self) -> str:
        return "".join(part for part in (self.province, self.city, self.county, self.town) if part)

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _strip_dashes(text: str) -> str:
    text = normalize_width(text).strip()
    text = re.sub(r"^[—\-–－~～·\s]+|[—\-–－~～·\s]+$", "", text)
    return text.strip()


def split_region(raw: str) -> list[str]:
    """按顿号分号拆分多地区/多单位，并剔除 PDF 里的破折号占位。"""
    text = normalize_width(raw or "")
    parts = re.split(r"[、;；]", text)
    return [part.strip() for part in parts if part.strip() not in _DASH_TOKENS and part.strip()]


def _match_province(text: str) -> tuple[str, str] | None:
    for alias, full in _PROVINCE_PATTERNS:
        if text.startswith(alias) and len(text) > len(alias):
            return full, text[len(alias):]
        if text == alias:
            return full, ""
    return None


def _take_admin_token(text: str) -> tuple[str, str]:
    """从片段开头取一个行政区 token，如 德阳市 / 罗江区 / 龙山镇。"""
    # “西盟佤族自治县”“靖州苗族侗族自治县”：先匹配多字后缀，
    # 避免把专名中的“盟/州”误判为行政边界
    multi: tuple[int, str, str] | None = None
    for suffix in ("自治县", "自治州", "自治旗", "地区", "林区", "新区", "矿区"):
        position = text.find(suffix)
        if position >= 0:
            end = position + len(suffix)
            if end > len(suffix) and (multi is None or end < multi[0]):
                multi = (end, text[:end], text[end:])
    if multi is not None:
        # “普洱市西盟佤族自治县”：自治单元前已有市级边界时，先切市
        for index, char in enumerate(text[: multi[0]]):
            if char in "市县区旗":
                return text[: index + 1], text[index + 1:]
        return multi[1], multi[2]

    start = 0
    # “市中区”“镇江市”这类以行政区后缀字开头的专名，避免从首字切断
    if len(text) > 2 and text[0] in "市州县区旗盟镇" and text[1] not in "市州县区旗盟镇":
        start = 1
    index = start
    while index < len(text):
        char = text[index]
        if char in "市州县区旗盟镇":
            # “清镇市”“泉州市”“西盟县”：中间的“镇/州/盟”是专名的一部分
            nxt = text[index + 1] if index + 1 < len(text) else ""
            if char in "镇州盟" and nxt and nxt in "市州县区旗盟镇":
                index += 1
                continue
            return text[: index + 1], text[index + 1:]
        index += 1
    return "", text


def _is_org(text: str) -> bool:
    return any(keyword in text for keyword in ORG_KEYWORDS)


def _looks_org_tail(text: str) -> bool:
    return text.startswith(_ORG_TAIL_KEYWORDS)


def _trim_org_prefix(token: str) -> str:
    """去掉机构名前缀，只保留末尾的行政区。

    例如“群众艺术馆城固县”只取“城固县”，避免机构名被整体当作区县。
    仅识别多字机构名，避免把“大厂回族自治县”“团风县”这类地名误切。
    """
    if not token:
        return token
    cut = 0
    for prefix in _ORG_PREFIXES:
        position = token.rfind(prefix)
        if position >= 0:
            cut = max(cut, position + len(prefix))
    if 0 < cut < len(token):
        candidate = token[cut:]
        # 机构名后可能还带省份，如“公司四川省资中县”
        stripped = _match_province(candidate)
        if stripped:
            candidate = stripped[1]
        if len(candidate) >= 2 and candidate[-1] in "市县区旗":
            return candidate
    return token


def _fill_from_parentheses(
    original: str, province: str, city: str, county: str, town: str,
    default_province: str, default_city: str,
) -> tuple[str, str, str, str]:
    """仅在外部未解析出区县时，用末尾括号内的行政区回填。

    处理“王保福（勉县）”这类写法；而“广元市蜀道文化研究院（四川省豫剧团）”
    的外部行政区优先保留，不会被括号内容覆盖。
    """
    if county:
        return province, city, county, town
    matched = re.search(r"[（(]([^（）()]{2,20})[）)]\s*$", original)
    if not matched:
        return province, city, county, town
    inner = parse_region_piece(matched.group(1), province or default_province, city or default_city)
    if not inner.county:
        return province, city, county, town
    return (
        province or inner.province,
        city or inner.city,
        inner.county,
        town or inner.town,
    )



def parse_region_piece(
    raw: str,
    default_province: str = "",
    default_city: str = "",
) -> RegionInfo:
    """解析单个地区/单位片段。

    default_province / default_city 用于省市级名录缺少上级区划的简写，
    例如广元市名录只写“苍溪县文化馆”。
    """
    original = _strip_dashes(raw or "")
    if not original:
        return RegionInfo(raw=raw or "")

    province = ""
    province_detected = False
    rest = original
    matched = _match_province(rest)
    if matched:
        province, rest = matched
        province_detected = True
    elif default_province:
        province = default_province

    city = ""
    county = ""
    town = ""
    unit = ""

    # “市商务局”“市中医药管理局”等省略地名的单位
    if rest.startswith("市") and default_city and not re.fullmatch(r"市.{1,3}[区县]", rest):
        city = default_city
        rest = rest[1:]

    municipality = province in MUNICIPALITIES

    while rest:
        token, after = _take_admin_token(rest)
        if not token:
            break
        token = _trim_org_prefix(token)
        if "（" in token or "(" in token:
            break
        if token.endswith(_NON_ADMIN_AREA_SUFFIXES):
            break
        if token.endswith(("区", "县", "旗")) or (municipality and token.endswith("市")):
            if not county:
                county = token
            elif not town:
                town = token
            else:
                break
        elif token.endswith(("市", "州", "地区", "盟")):
            if not city and not municipality:
                city = token
            elif not county:
                county = token
            else:
                break
        elif token.endswith("镇"):
            if not town:
                town = token
            else:
                break
        else:  # pragma: no cover - _take_admin_token 只返回上述后缀
            break
        rest = after

    if rest:
        unit = original
    if not city and default_city and not province_detected:
        city = default_city

    # “王保福（勉县）”这类写法：外部没有区县时，用括号内行政区回填
    province, city, county, town = _fill_from_parentheses(
        original, province, city, county, town, default_province, default_city
    )

    # 只写到乡镇时按已确认的乡镇—区县表回填
    if not county and town:
        county = TOWN_COUNTIES.get(city, {}).get(town, "")

    # 历史区名/误写按市级作用域修正
    county = COUNTY_ALIASES.get(city, {}).get(county, county)

    if unit:
        level = "unit"
    elif town:
        level = "town"
    elif county:
        level = "county"
    elif city:
        level = "city"
    elif province:
        level = "province"
    else:
        level = "unknown"

    return RegionInfo(
        raw=original,
        province=province,
        city=city,
        county=county,
        town=town,
        protection_unit=unit,
        level=level,
    )


def parse_region_list(
    parts: list[str],
    default_province: str = "",
    default_city: str = "",
) -> list[RegionInfo]:
    """解析多个片段，并把上一段的市级信息补到缺少上级的片段上。"""
    regions: list[RegionInfo] = []
    inherited_city = default_city
    for part in parts:
        info = parse_region_piece(part, default_province, inherited_city)
        if info.city:
            inherited_city = info.city
        regions.append(info)
    return regions


def _unbalanced_open(text: str) -> bool:
    return text.count("(") + text.count("（") > text.count(")") + text.count("）")


def _has_paren(text: str) -> bool:
    return "(" in text or "（" in text


def _is_admin_piece(text: str) -> bool:
    info = parse_region_piece(text)
    return bool(info.city or info.county or info.town) and not info.protection_unit


def repair_name_region(name: str, region: str) -> tuple[str, list[str]]:
    """修复 PDF 折行造成的“项目名/地区”错位。

    Returns:
        (修复后的项目名, 地区/单位片段列表)
    """
    fixed_name = _strip_dashes(name or "")
    parts = split_region(region)
    kept: list[str] = []
    index = 0
    while index < len(parts):
        part = parts[index]

        # 项目名已包含该地区/单位（如名称单元格与申报单位连写），避免重复拼接
        if part and fixed_name.endswith(part):
            kept.append(part)
            index += 1
            continue

        # 名称括号未闭合，后续片段是名称的延续
        if _unbalanced_open(fixed_name) and (")" in part or "）" in part):
            fixed_name += part
            index += 1
            continue

        # “花腰带制作技艺” + “(白马人花腰带制作技艺)”：括号别名属于项目名
        if not _has_paren(fixed_name) and part.startswith(("(", "（")) and part.endswith((")", "）")):
            fixed_name += part
            index += 1
            continue

        # 单位名被顿号误切，如“四川省民族宗教事务、委员会”
        if (
            index + 1 < len(parts)
            and not _is_admin_piece(part)
            and not any(part.endswith(keyword) for keyword in ORG_KEYWORDS)
            and _looks_org_tail(parts[index + 1])
        ):
            kept.append(part + parts[index + 1])
            index += 2
            continue

        # 项目名的无标点延续，如“川派名医李孔定中医肺病” + “诊治技艺”
        if (
            not _is_admin_piece(part)
            and not _is_org(part)
            and not _match_province(part)
            and not _has_paren(part)
            and len(part) <= 10
        ):
            fixed_name += part
            index += 1
            continue

        kept.append(part)
        index += 1

    return fixed_name, kept
