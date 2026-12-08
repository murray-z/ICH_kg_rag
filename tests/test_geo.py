"""空间坐标、蜀道线路与模糊对齐的单元测试。"""

from __future__ import annotations

from ichkg.kg.clean import NameIndex, align_projects
from ichkg.kg.entities import ProjectEntity
from ichkg.normalize.geo import coordinate, shudao_lines, shudao_match


def test_coordinate_prefers_county() -> None:
    point = coordinate("四川省", "广元市", "剑阁县")
    assert point is not None
    latitude, longitude, level = point
    assert level == "county"
    assert 30 < latitude < 34
    assert 103 < longitude < 108


def test_shudao_lines_by_county_and_name() -> None:
    assert shudao_lines(province="四川省", county="剑阁县") == ["金牛道"]
    assert shudao_lines(province="四川省", name="米仓道古道") == ["米仓道"]
    assert shudao_lines(province="北京市", county="海淀区") == []


def test_shudao_lines_uses_city_and_name_context() -> None:
    # 只到市级时按市域主线路兜底
    assert shudao_lines(province="四川省", city="广元市", name="石雕（白花石刻）") == ["金牛道"]
    # 子项名含走廊区县时优先精细定位
    assert shudao_lines(province="四川省", city="广元市", name="端公戏（旺苍端公戏）") == ["米仓道"]
    assert shudao_match(province="四川省", city="广元市", name="端公戏（旺苍端公戏）")[1] == "name_county"
    # 非走廊地区不再因“荔枝”误判
    assert shudao_lines(province="四川省", name="合江荔枝栽培技术及相关习俗") == []
    # 强关键词可独立判定
    assert shudao_lines(province="四川省", name="剑门蜀道古柏保护习俗") == ["金牛道"]


def _project(entity_id: str, name: str, category: str) -> ProjectEntity:
    return ProjectEntity(entity_id=entity_id, name=name, name_norm=name, category=category)


def test_fuzzy_alignment_marks_candidate() -> None:
    national = _project("proj_nat_1", "剑门豆腐制作技艺", "传统技艺")
    provincial = _project("proj_sc_1", "剑门关豆腐制作技艺", "传统技艺")
    index = NameIndex([national])
    alignments, stats = align_projects([provincial], index, 1.0, 0.95)
    assert stats["fuzzy"] == 1
    assert alignments[0].relation == "candidate_same_as"
    assert alignments[0].level == "fuzzy"
