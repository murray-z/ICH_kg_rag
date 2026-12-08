"""走廊项目正文补充的单元测试。"""

from __future__ import annotations

from ichkg.kg.content import (
    enrich_content,
    specific_keys,
)
from ichkg.kg.entities import ProjectItemEntity


def _item(
    name: str,
    level: str,
    province: str = "四川省",
    city: str = "",
    county: str = "",
    content: str = "",
    lines: list[str] | None = None,
) -> ProjectItemEntity:
    return ProjectItemEntity(
        entity_id=f"item_{name}_{city}_{county}",
        project_id="proj_x",
        name=name,
        name_norm=name,
        level=level,
        province=province,
        city=city,
        county=county,
        content=content,
        shudao_lines=lines or ["金牛道"],
    )


def test_specific_keys_extracts_inner_alias_and_drops_generic() -> None:
    assert specific_keys("民间绣活（麻柳刺绣）") == {"麻柳刺绣"}
    assert specific_keys("龙舞") == set()
    assert specific_keys("龙舞（安仁板凳龙、盐亭桃子龙）") == {"安仁板凳龙", "盐亭桃子龙"}


def test_national_content_reused_only_for_same_region() -> None:
    national = _item(
        "龙舞（安仁板凳龙）",
        "国家级",
        city="达州市",
        content="安仁板凳龙是达州传统舞蹈。",
    )
    same = _item("龙舞（安仁板凳龙、盐亭桃子龙）", "省级", city="达州市", county="达县")
    other = _item("龙舞（安仁板凳龙、盐亭桃子龙）", "省级", city="绵阳市", county="盐亭县")

    stats = enrich_content([same, other], [national], [])

    assert same.content == national.content
    assert same.content_source == "ihchina_national"
    assert not other.content
    assert stats["after_with_content"] == 1


def test_external_record_respects_region() -> None:
    record = {
        "source": "gysdag",
        "region": "广元市",
        "source_url": "http://example.com/gysdag",
        "title": "白花石刻",
        "content": "白花石刻是广元市利州区的传统雕刻艺术，以本地白花石为原料。" * 6,
    }
    local = _item("石刻工艺（白花石刻、雾山石刻）", "省级", city="广元市", county="市中区")
    other = _item("石刻工艺（白花石刻、雾山石刻）", "省级", city="绵阳市", county="江油市")

    enrich_content([local, other], [], [record])

    assert local.content_source == "gysdag"
    assert local.content_url == record["source_url"]
    assert not other.content


def test_manual_record_binds_by_project_name() -> None:
    record = {
        "source": "gy_manual",
        "region": "广元市",
        "source_url": "http://example.com/manual",
        "title": "广元黑釉亮天下",
        "match_project": "四川陶瓷制作技艺（广元窑陶瓷烧制技艺）",
        "content": "广元窑始烧于唐代，以黑釉瓷器著称，兼具南北瓷窑特点。" * 6,
        "confidence": "high",
    }
    local = _item(
        "四川陶瓷制作技艺（广元窑陶瓷烧制技艺）",
        "省级",
        city="广元市",
        county="利州区",
    )
    other = _item("四川陶瓷制作技艺（广元窑陶瓷烧制技艺）", "省级", city="绵阳市")

    enrich_content([local, other], [], [record])

    assert local.content_source == "gy_manual"
    assert local.content_confidence == "high"
    assert not other.content


def test_manual_record_accepts_short_content_from_80_chars() -> None:
    short = {
        "source": "gy_manual",
        "region": "广元市",
        "source_url": "http://example.com/short",
        "match_project": "上寺牛灯",
        "content": "上" * 80,
        "confidence": "low",
    }
    too_short = {
        **short,
        "match_project": "上寺扯面制作技艺",
        "content": "上" * 79,
    }
    accepted = _item("上寺牛灯", "市级", city="广元市")
    rejected = _item("上寺扯面制作技艺", "市级", city="广元市")

    enrich_content([accepted, rejected], [], [short, too_short])

    assert accepted.content_source == "gy_manual"
    assert accepted.content_confidence == "low"
    assert not rejected.content
