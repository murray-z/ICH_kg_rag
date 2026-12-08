"""线路节点层测试：校验、线路段与项目关联规则。"""

from __future__ import annotations

from ichkg.kg.entities import ProjectItemEntity
from ichkg.kg.linegraph import build_line_graph


def _item(entity_id: str, county: str, city: str, line: str, lat: float, lon: float):
    return ProjectItemEntity(
        entity_id=entity_id,
        project_id="p1",
        name="测试项目",
        name_norm="测试项目",
        county=county,
        city=city,
        latitude=lat,
        longitude=lon,
        shudao_lines=[line],
    )


NODES = [
    {
        "name": "剑门关",
        "node_type": "关隘",
        "line": "金牛道",
        "admin": "四川省广元市剑阁县",
        "lat": 32.22,
        "lon": 105.56,
        "coord_source": "test",
        "source_url": "https://example.gov.cn/a",
        "confidence": "high",
    },
    {
        "name": "翠云廊古柏群",
        "node_type": "古柏群",
        "line": "金牛道",
        "admin": "四川省广元市剑阁县",
        "lat": 32.20,
        "lon": 105.55,
        "coord_source": "test",
        "source_url": "https://example.gov.cn/b",
    },
    {
        "name": "明月峡栈道段",
        "node_type": "栈道段",
        "line": "金牛道",
        "admin": "四川省广元市朝天区",
        "lat": 32.68,
        "lon": 105.85,
        "coord_source": "test",
        "source_url": "https://example.gov.cn/c",
    },
    {
        "name": "错误节点",
        "node_type": "遗址",
        "line": "金牛道",
        "admin": "四川省广元市剑阁县",
        "lat": 32.2,
        "lon": 105.5,
    },
    {
        "name": "越界节点",
        "node_type": "关隘",
        "line": "不存在线",
        "admin": "四川省广元市剑阁县",
        "lat": 32.2,
        "lon": 105.5,
    },
]


def test_build_line_graph_filters_invalid_nodes():
    result = build_line_graph([], NODES)
    assert result["stats"]["nodes"] == 3
    assert result["stats"]["invalid_rows"] == 2
    assert result["stats"]["nodes_per_line"]["金牛道"] == 3


def test_build_line_graph_segments_follow_sequence():
    result = build_line_graph([], NODES)
    segments = result["segments"]
    assert len(segments) == 2
    assert segments[0].line == "金牛道"
    assert segments[0].length_km is not None


def test_build_line_graph_links_by_county_and_city_distance():
    items = [
        _item("item1", "剑阁县", "广元市", "金牛道", 32.21, 105.55),
        _item("item2", "昭化区", "广元市", "金牛道", 32.32, 105.64),
        _item("item3", "利州区", "广元市", "金牛道", 32.43, 105.84),
    ]
    result = build_line_graph(items, NODES)
    links = result["links"]
    pairs = {(link.project_item, link.node, link.match_level) for link in links}
    # 同县直接关联
    assert ("item1", "node_" + _stable("金牛道", "剑门关"), "county") in pairs
    # 同市且 25km 内关联
    assert any(
        link.project_item == "item2" and link.match_level == "city" for link in links
    )
    # 同市但超出阈值的利州区不应关联剑阁节点
    assert not any(
        link.project_item == "item3" and link.match_level == "city" for link in links
    )


def _stable(line: str, name: str) -> str:
    from ichkg.kg.linegraph import _stable as stable

    return stable((line, name))
