"""非遗门类标签归一。"""

from __future__ import annotations

CANONICAL_CATEGORIES = [
    "民间文学",
    "传统音乐",
    "传统舞蹈",
    "传统戏剧",
    "曲艺",
    "传统体育、游艺与杂技",
    "传统美术",
    "传统技艺",
    "传统医药",
    "民俗",
]

# 国家级名录早期使用“民间音乐/民间舞蹈”等旧分类，统一映射到现行十大门类。
CATEGORY_ALIASES = {
    "民间文学": "民间文学",
    "民间音乐": "传统音乐",
    "传统音乐": "传统音乐",
    "民间舞蹈": "传统舞蹈",
    "传统舞蹈": "传统舞蹈",
    "戏曲": "传统戏剧",
    "传统戏剧": "传统戏剧",
    "曲艺": "曲艺",
    "杂技与竞技": "传统体育、游艺与杂技",
    "传统游艺、杂技与竞技": "传统体育、游艺与杂技",
    "传统体育": "传统体育、游艺与杂技",
    "民间杂技": "传统体育、游艺与杂技",
    "民间美术": "传统美术",
    "传统美术": "传统美术",
    "民间手工技艺": "传统技艺",
    "手工技艺": "传统技艺",
    "传统手工技艺": "传统技艺",
    "传统技艺": "传统技艺",
    "传统医药": "传统医药",
    "民俗": "民俗",
    "文化空间": "民俗",
    "民间知识": "民俗",
}


def normalize_category(label: str) -> str:
    text = (label or "").strip()
    return CATEGORY_ALIASES.get(text, text)


def categories_compatible(left: str, right: str) -> bool:
    """空类别视为兼容；否则比较归一后的门类。"""
    first = normalize_category(left)
    second = normalize_category(right)
    return not first or not second or first == second
