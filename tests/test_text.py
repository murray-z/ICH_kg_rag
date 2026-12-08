from ichkg.normalize import (
    html_to_text,
    normalize_name,
    normalize_width,
    parse_batch,
    stable_key,
)


def test_normalize_width():
    assert normalize_width("ＡＢＣ１２３") == "ABC123"


def test_normalize_name_removes_brackets_and_spaces():
    assert normalize_name(" 苗族古歌（簪汪传） ") == "苗族古歌簪汪传"
    assert normalize_name("川北薅草锣鼓[扩展]") == "川北薅草锣鼓扩展"


def test_parse_batch():
    assert parse_batch("2021(第五批)") == "第五批"
    assert parse_batch("2006（第一批）") == "第一批"
    assert parse_batch("") == ""


def test_stable_key_is_stable():
    first = stable_key("非遗项目", "麻柳刺绣", "四川省广元市")
    second = stable_key("非遗项目", "麻柳刺绣 ", "四川省广元市")
    assert first == second
    assert len(first) == 16


def test_html_to_text():
    raw = "申报地区或单位：四川省剑阁县&lt;br /&gt;\n&lt;br /&gt;\u3000\u3000剑门关豆腐"
    assert html_to_text(raw) == "申报地区或单位：四川省剑阁县\n\n剑门关豆腐"
