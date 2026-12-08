from ichkg.normalize.region import (
    parse_region_list,
    parse_region_piece,
    repair_name_region,
    split_region,
)


def test_parse_region_piece_admin_levels():
    assert parse_region_piece("贵州省台江县").county == "台江县"
    info = parse_region_piece("贵州省贵阳市清镇市")
    assert (info.province, info.city, info.county) == ("贵州省", "贵阳市", "清镇市")
    assert parse_region_piece("福建省泉州市").city == "泉州市"
    assert parse_region_piece("乐山市市中区").county == "市中区"
    assert parse_region_piece("河北省丰宁满族自治县").county == "丰宁满族自治县"
    assert parse_region_piece("北京市宣武区").county == "宣武区"
    assert parse_region_piece("上海市").level == "province"


def test_parse_region_piece_autonomous_counties_are_not_truncated():
    info = parse_region_piece("云南省普洱市西盟佤族自治县")
    assert (info.city, info.county) == ("普洱市", "西盟佤族自治县")

    info = parse_region_piece("湖南省怀化市靖州苗族侗族自治县")
    assert (info.city, info.county) == ("怀化市", "靖州苗族侗族自治县")

    info = parse_region_piece("四川省阿坝藏族羌族自治州茂县")
    assert info.county == "茂县"
    assert info.city == "阿坝藏族羌族自治州"


def test_parse_region_piece_units_and_defaults():
    info = parse_region_piece("皇泽寺博物馆", "四川省", "广元市")
    assert (info.province, info.city) == ("四川省", "广元市")
    assert info.protection_unit == "皇泽寺博物馆"
    assert info.level == "unit"

    info = parse_region_piece("苍溪县文化馆", "四川省", "广元市")
    assert info.county == "苍溪县"
    assert info.protection_unit == "苍溪县文化馆"

    info = parse_region_piece("市商务局", "四川省", "广元市")
    assert info.city == "广元市"
    assert info.protection_unit == "市商务局"


def test_parse_region_piece_extracts_admin_from_org_and_parentheses():
    info = parse_region_piece("汉中市群众艺术馆城固县五郎庙镇文化广电站", "陕西省", "汉中市")
    assert (info.city, info.county, info.town) == ("汉中市", "城固县", "五郎庙镇")

    info = parse_region_piece("王保福（勉县）", "陕西省", "汉中市")
    assert info.county == "勉县"
    assert info.protection_unit == "王保福(勉县)"


def test_parse_region_piece_town_fallback_and_legacy_county():
    info = parse_region_piece("宝轮镇革命老区建设促进会", "四川省", "广元市")
    assert info.county == "利州区"
    assert info.town == "宝轮镇"
    assert info.protection_unit == "宝轮镇革命老区建设促进会"

    assert parse_region_piece("广元市苍江县陵江镇综合文化站").county == "苍溪县"
    assert parse_region_piece("广元市市中区文化体育旅游局").county == "利州区"
    assert parse_region_piece("乐山市市中区").county == "市中区"
    # 机构关键词出现在地名首字时不能被误切
    assert parse_region_piece("湖北省黄冈市团风县").county == "团风县"
    assert parse_region_piece("河南省驻马店市").city == "驻马店市"


def test_split_region_drops_dash_tokens():
    assert split_region("宜宾市兴文县、—") == ["宜宾市兴文县"]
    assert split_region("成都市、宜宾市江安县") == ["成都市", "宜宾市江安县"]


def test_repair_pdf_line_wrap_name():
    name, parts = repair_name_region(
        "畜肉菜肴传统制作技艺(简阳羊肉汤传统制", "作技艺)、成都市简阳市"
    )
    assert name == "畜肉菜肴传统制作技艺(简阳羊肉汤传统制作技艺)"
    assert parts == ["成都市简阳市"]

    name, parts = repair_name_region("花腰带制作技艺", "(白马人花腰带制作技艺)、绵阳市平武县")
    assert name == "花腰带制作技艺(白马人花腰带制作技艺)"
    assert parts == ["绵阳市平武县"]

    name, parts = repair_name_region("川派名医李孔定中医肺病", "诊治技艺、四川省中医药管理局")
    assert name == "川派名医李孔定中医肺病诊治技艺"
    assert parts == ["四川省中医药管理局"]


def test_repair_merges_split_org_names():
    name, parts = repair_name_region("阿尼嘎萨", "四川省民族宗教事务、委员会")
    assert name == "阿尼嘎萨"
    assert parts == ["四川省民族宗教事务委员会"]

    _, parts = repair_name_region("剑门蜀道古柏保护习俗", "四川省重点中华文化、研究院蜀道研究院")
    assert parts == ["四川省重点中华文化研究院蜀道研究院"]


def test_repair_keeps_region_already_inside_name():
    name, parts = repair_name_region(
        "龙舞（泸州雨坛彩龙、遂宁耍旱龙）",
        "遂宁市民间文化研究会",
    )
    assert name == "龙舞(泸州雨坛彩龙、遂宁耍旱龙)"
    assert parts == ["遂宁市民间文化研究会"]

    name, parts = repair_name_region("骀日节", "阿坝州嘉绒文化研究会")
    assert name == "骀日节"
    assert parts == ["阿坝州嘉绒文化研究会"]


def test_parse_region_list_inherits_city():
    regions = parse_region_list(["阿坝州九寨沟县", "茂县"], "四川省")
    assert regions[0].city == "阿坝州"
    assert regions[0].county == "九寨沟县"
    assert regions[1].city == "阿坝州"
    assert regions[1].county == "茂县"
