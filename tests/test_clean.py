from ichkg.kg.clean import (
    NameIndex,
    _audit_integrity,
    _repair_inheritor_project_name,
    align_openkg,
    align_projects,
    base_name,
    batch_info,
    build_inheritors,
    build_national_projects,
    build_project_name_index,
    build_regional_projects,
    norm_code,
    year_from_url,
)
from ichkg.kg.entities import ProjectEntity


def _national_row(**overrides):
    row = {
        "id": "1",
        "title": "苗族古歌",
        "num": "Ⅰ-1",
        "type": "民间文学",
        "cate": "新增项目",
        "rx_time": "2006</br>(第一批)",
        "province": "贵州省台江县",
        "protect_unit": "台江县非物质文化遗产保护中心",
        "content": "简介",
    }
    row.update(overrides)
    return row


def test_batch_and_name_helpers():
    assert batch_info("2006</br>(第一批)") == ("第一批", "2006")
    assert batch_info("2025(2025年（第六批）)") == ("第六批", "2025")
    assert base_name("剪纸（蔚县剪纸）") == "剪纸"
    assert norm_code("Ⅳ-16\xa0") == norm_code("Ⅳ-16")


def test_build_national_projects_groups_by_code():
    rows = [
        _national_row(),
        _national_row(id="2", province="贵州省黄平县"),
        _national_row(id="3", title="苗族古歌（簪汪传）", province="贵州省贵阳市清镇市"),
    ]
    projects, items = build_national_projects(rows)

    assert len(projects) == 1
    assert len(items) == 3
    project = projects[0]
    assert project.name == "苗族古歌"
    assert project.code == "Ⅰ-1"
    assert project.item_count == 3
    assert project.batch == "第一批"
    assert {item.project_id for item in items} == {project.entity_id}
    assert items[0].province == "贵州省"
    assert items[0].county == "台江县"


def test_build_national_projects_keeps_different_codes_apart():
    projects, _ = build_national_projects(
        [_national_row(), _national_row(id="9", num="Ⅰ-2", title="布洛陀")]
    )
    assert {project.name for project in projects} == {"苗族古歌", "布洛陀"}


def test_build_regional_projects_repairs_text_and_groups():
    rows = [
        {"name": "花腰带制作技艺", "category": "传统技艺", "batch": "第七批",
         "region": "(白马人花腰带制作技艺)、绵阳市平武县", "num": "SC-VIII-216"},
        {"name": "花腰带制作技艺", "category": "传统技艺", "batch": "第七批",
         "region": "(硗碛花腰带编织技艺)、雅安市宝兴县", "num": "SC-VIII-216"},
    ]
    projects, items = build_regional_projects(
        rows, "scgov_provincial", "省级", "proj_sc", "四川省", ""
    )

    assert len(projects) == 1
    assert projects[0].name == "花腰带制作技艺"
    assert projects[0].item_count == 2
    assert items[0].name == "花腰带制作技艺（白马人花腰带制作技艺）"
    assert items[0].city == "绵阳市"
    assert items[0].county == "平武县"
    assert items[1].county == "宝兴县"


def test_build_regional_projects_uses_default_city():
    rows = [
        {"name": "武则天传说", "category": "民间文学", "batch": "第六批",
         "region": "皇泽寺博物馆", "num": "Ⅰ-1"},
        {"name": "剑门金银错技艺", "category": "传统技艺", "batch": "第七批",
         "region": "剑阁县", "num": "Ⅷ-1"},
    ]
    _, items = build_regional_projects(
        rows, "guangyuan_municipal", "市级", "proj_gy", "四川省", "广元市"
    )
    assert items[0].city == "广元市"
    assert items[0].protection_unit == "皇泽寺博物馆"
    assert items[1].city == "广元市"
    assert items[1].county == "剑阁县"


def test_inheritor_disambiguation_by_project():
    projects, _ = build_national_projects(
        [
            _national_row(num="Ⅰ-1", title="抖空竹", type="传统体育"),
            _national_row(id="8", num="Ⅴ-1", title="苏州评弹", type="曲艺"),
        ]
    )
    by_code = {norm_code(project.code): project for project in projects}
    by_name = {project.name_norm: [project] for project in projects}

    rows = [
        {"id": "1", "title": "张国良", "num": "01-0035", "project": "抖空竹",
         "project_num": "Ⅰ-1", "type": "传统体育", "province": "北京市宣武区",
         "rx_time": "01(2007年（第一批）)", "sex": "男", "nation": "汉族"},
        {"id": "2", "title": "张国良", "num": "03-1153", "project": "苏州评弹",
         "project_num": "Ⅴ-1", "type": "曲艺", "province": "江苏省苏州市",
         "rx_time": "03(2009年（第三批）)", "sex": "男", "nation": "汉族"},
    ]
    inheritors, by_num = build_inheritors(rows, by_code, by_name)

    assert len(inheritors) == 2
    assert inheritors[0].entity_id != inheritors[1].entity_id
    assert inheritors[0].project_id != inheritors[1].project_id
    assert set(by_num) == {"01-0035", "03-1153"}


def test_inheritor_without_num_uses_project_and_region():
    projects, _ = build_national_projects([_national_row()])
    by_code = {norm_code(project.code): project for project in projects}
    rows = [
        {"id": "1", "title": "王朝美", "num": "", "project": "苗族古歌",
         "project_num": "Ⅰ-1", "type": "民间文学", "province": "贵州省黄平县",
         "rx_time": "2025(2025年（第六批）)", "sex": "女", "nation": "苗族"},
    ]
    inheritors, by_num = build_inheritors(rows, by_code, {})
    assert len(inheritors) == 1
    assert inheritors[0].batch == "第六批"
    assert inheritors[0].county == "黄平县"
    assert by_num == {}


def test_align_projects_by_name():
    national, _ = build_national_projects(
        [_national_row(title="火腿制作技艺", num="Ⅷ-1", type="传统技艺", province="浙江省金华市")]
    )
    index = NameIndex(national)
    provincial, _ = build_regional_projects(
        [{"name": "火腿制作技艺（剑门火腿制作技艺）", "category": "传统技艺",
          "batch": "第七批", "region": "广元市剑阁县", "num": "SC-1"}],
        "scgov_provincial", "省级", "proj_sc", "四川省", "",
    )
    alignments, stats = align_projects(provincial, index, 0.9, 0.8)
    assert stats["exact"] == 1
    assert alignments[0].to_entity == national[0].entity_id


def test_align_openkg_by_code():
    projects, _ = build_national_projects([_national_row()])
    by_code = {norm_code(project.code): project for project in projects}
    nodes = [
        {"type": "非遗项目", "attrs": {"id": "Ⅰ-1", "name": "苗族古歌（簪汪传）"}},
        {"type": "传承人", "attrs": {"id": "01-0001", "name": "王安江"}},
    ]
    alignments, stats = align_openkg(nodes, by_code, {"01-0001": "inh_1"})
    assert stats["openkg_projects_matched"] == 1
    assert stats["openkg_inheritors_matched"] == 1
    assert {item.to_entity for item in alignments} == {
        projects[0].entity_id,
        "inh_1",
    }


def test_inheritor_prefers_project_name_over_wrong_code():
    """传承人编号串号时，应按项目名纠正链接（晋剧误写为川剧编号）。"""
    projects, _ = build_national_projects(
        [
            _national_row(id="1", num="Ⅳ-18", title="晋剧", type="传统戏剧"),
            _national_row(id="2", num="Ⅳ-12", title="川剧", type="传统戏剧"),
        ]
    )
    by_code = {norm_code(project.code): project for project in projects}
    by_name = build_project_name_index(projects)
    rows = [
        {"id": "1", "title": "吴同", "num": "03-0988", "project": "晋剧",
         "project_num": "Ⅳ-12", "type": "传统戏剧", "province": "河北省张家口市",
         "rx_time": "03(2009年（第三批）)", "sex": "男", "nation": "汉族"},
    ]
    inheritors, _ = build_inheritors(rows, by_code, by_name)

    target = next(project for project in projects if project.name == "晋剧")
    assert inheritors[0].project_id == target.entity_id
    assert inheritors[0].project_name == "晋剧"


def test_inheritor_skips_incompatible_code():
    """项目名无法匹配且编号对应项目名不兼容时，不应强行链接。"""
    projects, _ = build_national_projects(
        [_national_row(id="2", num="Ⅳ-12", title="川剧", type="传统戏剧")]
    )
    by_code = {norm_code(project.code): project for project in projects}
    rows = [
        {"id": "1", "title": "测试人", "num": "03-0988", "project": "晋剧",
         "project_num": "Ⅳ-12", "type": "传统戏剧", "province": "河北省",
         "rx_time": "03(2009年（第三批）)", "sex": "男", "nation": "汉族"},
    ]
    inheritors, _ = build_inheritors(rows, by_code, build_project_name_index(projects))
    assert inheritors[0].project_id == ""


def test_inheritor_matches_pua_name_variant():
    """来源中的私用区字符（\\ue81b 对应 㑇）不应阻断编号兜底链接。"""
    projects, _ = build_national_projects(
        [_national_row(num="Ⅲ-34", title="㑇舞", type="传统舞蹈")]
    )
    by_code = {norm_code(project.code): project for project in projects}
    rows = [
        {"id": "1", "title": "班文玉", "num": "05-2239", "project": "\ue81b舞",
         "project_num": "Ⅲ-34", "type": "传统舞蹈", "province": "四川省九寨沟县",
         "rx_time": "05(2018年（第五批）)", "sex": "男", "nation": "藏族"},
    ]
    inheritors, _ = build_inheritors(rows, by_code, build_project_name_index(projects))
    assert inheritors[0].project_id == projects[0].entity_id


def test_regional_batch_year_from_source_url():
    assert year_from_url("https://www.sc.gov.cn/10462/zfwjts/2023/4/10/a.pdf") == "2023"
    assert year_from_url("http://swglj.cngy.gov.cn/New/show/20210303092414019.html") == "2021"
    assert year_from_url("https://swglj.cngy.gov.cn/gongkai/show/20240417172253032.html") == "2024"
    assert year_from_url("") == ""

    rows = [
        {"name": "李调元传说", "category": "民间文学", "batch": "第六批",
         "region": "德阳市罗江区", "num": "SC-I-33(6)",
         "source_url": "https://www.sc.gov.cn/10462/zfwjts/2023/4/10/a.pdf"},
    ]
    projects, items = build_regional_projects(
        rows, "scgov_provincial", "省级", "proj_sc", "四川省", ""
    )
    assert items[0].batch_year == "2023"
    assert projects[0].batch_year == "2023"


def test_regional_explicit_batch_year_wins():
    rows = [
        {"name": "张骞传说", "category": "民间文学", "batch": "第二批",
         "region": "汉中市", "num": "I-1", "batch_year": "2010",
         "source_url": "https://www.hanzhong.gov.cn/a/20978.shtml"},
    ]
    projects, items = build_regional_projects(
        rows, "hanzhong_municipal", "市级", "proj_hz", "陕西省", "汉中市"
    )
    assert items[0].batch_year == "2010"
    assert items[0].city == "汉中市"
    assert projects[0].batch_year == "2010"


def test_supplementary_rows_merge_and_keep_provenance():
    rows = [
        {"name": "七佛贡茶茶饼制作工艺", "category": "传统技艺", "batch": "第七批",
         "batch_year": "2024", "region": "广元市青川县文化馆", "num": "Ⅷ-1",
         "source_url": "https://example.org/official"},
        {"name": "七佛贡茶茶饼制作工艺", "category": "传统技艺", "batch": "第四批",
         "batch_year": "2014", "region": "广元市青川县文化馆", "num": "Ⅷ-121",
         "source_url": "https://example.org/secondary",
         "source_id": "scgov_provincial_supplement",
         "source_quality": "secondary", "confidence": "medium", "verify": True,
         "evidence": "二手转录", "verify_note": "编号待核"},
    ]
    projects, items = build_regional_projects(
        rows, "scgov_provincial", "省级", "proj_sc", "四川省", ""
    )

    assert len(projects) == 1
    project = projects[0]
    assert project.item_count == 2
    assert project.sources == ["scgov_provincial", "scgov_provincial_supplement"]
    assert project.source_quality == "mixed"
    assert project.confidence == "medium"
    assert project.verify is True
    assert project.evidence == ["二手转录"]
    assert project.batch == "第四批"

    secondary = next(item for item in items if item.source_quality == "secondary")
    assert secondary.source_url == "https://example.org/secondary"
    assert secondary.source_id == "scgov_provincial_supplement"
    assert secondary.confidence == "medium"
    assert secondary.verify is True
    assert secondary.verify_note == "编号待核"


def test_supplementary_only_project_is_secondary():
    rows = [
        {"name": "柏垭唢呐", "category": "传统音乐", "batch": "第五批",
         "batch_year": "2018", "region": "广元市", "num": "",
         "source_url": "https://example.org/news",
         "source_id": "guangyuan_municipal_supplement",
         "source_quality": "secondary", "confidence": "low", "verify": True,
         "evidence": "报纸名单"},
    ]
    projects, items = build_regional_projects(
        rows, "guangyuan_municipal", "市级", "proj_gy", "四川省", "广元市"
    )
    assert len(projects) == 1
    assert projects[0].source_quality == "secondary"
    assert projects[0].confidence == "low"
    assert projects[0].sources == ["guangyuan_municipal_supplement"]
    assert items[0].city == "广元市"


def test_audit_integrity_passes_complete_batches():
    batches = [
        ("第一批", "2006"), ("第二批", "2010"), ("第三批", "2013"),
        ("第四批", "2014"), ("第五批", "2018"), ("第六批", "2021"),
        ("第七批", "2024"),
    ]
    rows = [
        {"name": f"测试项目{i}", "category": "传统音乐", "batch": batch,
         "batch_year": year, "region": "广元市", "source_url": "https://example.org"}
        for i, (batch, year) in enumerate(batches)
    ]
    projects, items = build_regional_projects(
        rows, "guangyuan_municipal", "市级", "proj_gy", "四川省", "广元市"
    )
    report = _audit_integrity(projects, items, [], [])

    assert report["ok"] is True
    assert report["batch_coverage"]["guangyuan"]["missing"] == []
    assert report["batch_coverage"]["guangyuan"]["counts"]["第七批"] == 1


def test_audit_integrity_detects_orphan_and_missing_provenance():
    rows = [
        {"name": "柏垭唢呐", "category": "传统音乐", "batch": "第五批",
         "batch_year": "2018", "region": "广元市",
         "source_url": "https://example.org/news",
         "source_id": "guangyuan_municipal_supplement",
         "source_quality": "secondary", "confidence": "medium", "verify": True,
         "evidence": "报纸名单"},
    ]
    projects, items = build_regional_projects(
        rows, "guangyuan_municipal", "市级", "proj_gy", "四川省", "广元市"
    )
    items[0].project_id = "missing_project"
    items[0].evidence = ""
    report = _audit_integrity(projects, items, [], [])

    assert report["ok"] is False
    assert report["referential"]["items_with_unknown_project"] == 1
    assert report["referential"]["project_item_count_mismatch"] == 1
    assert report["provenance"]["secondary_missing_evidence"] == 1
    assert any("items_with_unknown_project" in error for error in report["errors"])
    assert any("secondary_missing_evidence" in error for error in report["errors"])
    # verify=True 且官方公告未公布明细，标记为 not_public，不再计为待核警告
    assert report["provenance"]["secondary_not_public_items"] == 1
    assert report["warnings"] == []


def test_repair_inheritor_project_name_variants() -> None:
    project = ProjectEntity(
        entity_id="proj_nat_test",
        name="沙力搏尔式摔跤",
        name_norm="沙力搏尔式摔跤",
        aliases=["沙力搏尔式摔跤"],
    )
    # 错字：博 -> 搏
    assert _repair_inheritor_project_name("沙力博尔式摔跤", project) == "沙力搏尔式摔跤"
    # 多值字段保持原样，避免误合并
    assert _repair_inheritor_project_name("甲,乙", project) == "甲,乙"
    # 无关名称不强行改写
    assert _repair_inheritor_project_name("完全不同的项目", project) == "完全不同的项目"

    truncated = ProjectEntity(
        entity_id="proj_nat_test2",
        name="蒸馏酒传统酿造技艺",
        name_norm="蒸馏酒传统酿造技艺",
        aliases=["蒸馏酒传统酿造技艺（沱牌曲酒传统酿造技艺）"],
    )
    assert (
        _repair_inheritor_project_name(
            "蒸馏酒传统酿造技艺（沱牌曲酒传统酿造技艺", truncated
        )
        == "蒸馏酒传统酿造技艺（沱牌曲酒传统酿造技艺）"
    )


def test_county_backfill_and_historical_name_unification():
    """县区缺失时从保护单位回填，历史县名统一到现行名称。"""
    from ichkg.kg.clean import _apply_geo
    from ichkg.kg.entities import ProjectItemEntity

    def item(**overrides):
        data = {
            "entity_id": "item_test",
            "project_id": "proj_test",
            "name": "测试项目",
            "name_norm": "测试项目",
            "province": "四川省",
            "city": "广元市",
            "county": "",
            "protection_unit": "",
            "protection_units": [],
        }
        data.update(overrides)
        return ProjectItemEntity(**data)

    backfilled = item(protection_unit="旺苍县文化馆", protection_units=["旺苍县文化馆"])
    historical = item(county="达县", city="达州市", protection_unit="达州市文化馆")
    _apply_geo([], [backfilled, historical], [])
    assert backfilled.county == "旺苍县"
    assert backfilled.region_source == "protection_unit"
    assert historical.county == "达川区"
    assert historical.region_source == "canonical_name"


def test_infer_county_requires_unique_candidate():
    from ichkg.kg.clean import _infer_county
    from ichkg.kg.entities import ProjectItemEntity

    ambiguous = ProjectItemEntity(
        entity_id="a",
        project_id="p",
        name="x",
        name_norm="x",
        protection_unit="广元市文化馆",
        protection_units=["广元市文化馆", "旺苍县文化馆", "剑阁县文化馆"],
    )
    assert _infer_county(ambiguous) == ""


def test_apply_region_overrides_fills_only_missing_county(tmp_path):
    from ichkg.kg.entities import ProjectItemEntity
    from ichkg.kg.regionfix import apply_region_overrides, load_region_overrides

    path = tmp_path / "regions.jsonl"
    path.write_text(
        "\n".join(
            [
                '{"match_project": "射箭提阳戏", "city": "广元市", '
                '"county": "昭化区", "source_url": "http://example.com/a", '
                '"evidence": "广元市文广旅局：分布在昭化区"}',
                "not-json",
                '{"match_project": "剑南春酒传统酿造技艺", "city": "德阳市", '
                '"county": "绵竹市", "source_url": "http://example.com/b", '
                '"evidence": "绵竹市政府"}',
            ]
        ),
        encoding="utf-8",
    )
    overrides = load_region_overrides(path)
    assert len(overrides) == 2

    empty = ProjectItemEntity(
        entity_id="i1", project_id="p", name="射箭提阳戏", name_norm="射箭提阳戏",
        city="广元市",
    )
    filled = ProjectItemEntity(
        entity_id="i2", project_id="p", name="射箭提阳戏", name_norm="射箭提阳戏",
        city="广元市", county="剑阁县",
    )
    other_city = ProjectItemEntity(
        entity_id="i3", project_id="p", name="射箭提阳戏", name_norm="射箭提阳戏",
        city="绵阳市",
    )
    applied = apply_region_overrides([empty, filled, other_city], overrides)

    assert applied == 1
    assert empty.county == "昭化区"
    assert empty.region_source == "manual_region"
    assert "昭化区" in empty.region_note
    assert filled.county == "剑阁县"
    assert other_city.county == ""
