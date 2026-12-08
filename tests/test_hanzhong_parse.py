from ichkg.sources.hanzhong import parse_paragraph_items

PARAGRAPHS = [
    "一、民间文学（2项）",
    "1 Ⅰ—1 张骞传说 汉中市",
    "2 Ⅰ—2 蔡伦造纸传说 洋县",
    "二、传统音乐（1项）",
    "3 Ⅱ—1 镇巴民歌 镇巴县",
]


def test_parse_paragraph_items():
    items = parse_paragraph_items(
        PARAGRAPHS, "第二批", "http://example.com", "2010"
    )
    assert len(items) == 3
    assert items[0]["name"] == "张骞传说"
    assert items[0]["category"] == "民间文学"
    assert items[0]["region"] == "汉中市"
    assert items[0]["num"] == "I-1"
    assert items[0]["batch_year"] == "2010"
    assert items[1]["region"] == "洋县"
    assert items[2]["category"] == "传统音乐"
    assert items[2]["name"] == "镇巴民歌"


def test_parse_paragraph_items_splits_concatenated_unit():
    items = parse_paragraph_items(
        ["1 VIII—11 神仙豆腐制作技艺佛坪县文化馆"], "第二批", "http://example.com"
    )
    assert items[0]["name"] == "神仙豆腐制作技艺"
    assert items[0]["region"] == "佛坪县文化馆"


def test_parse_paragraph_items_skips_non_items():
    items = parse_paragraph_items(
        ["汉中市人民政府文件", "附件"], "第二批", "http://example.com"
    )
    assert items == []
