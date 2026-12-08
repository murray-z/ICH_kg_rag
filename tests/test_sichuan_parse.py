from ichkg.sources.sichuan import parse_doc_text, parse_pdf_text

TEXT = """
附件1
第六批省级非物质文化遗产代表性项目名录
(共207项)
一、民间文学(5项)
序号
项目编号
项目名称
申报地区或单位
１
ＳＣ－Ⅰ－３３(６)
李调元传说
德阳市罗江区
２
ＳＣ－Ⅰ－３４(６)
李白民间故事
绵阳市江油市
二、传统音乐(2项)
１
ＳＣ－Ⅱ－７３(６)
文殊院川腔梵呗唱诵
成都市文殊院
２
ＳＣ－Ⅱ－７４(６)
四川吟诵(绵州吟诵)
绵阳市
— 3 —
"""


def test_parse_pdf_text():
    items = parse_pdf_text(TEXT, "第六批", "http://example.com/a.pdf")
    assert len(items) == 4
    assert items[0]["name"] == "李调元传说"
    assert items[0]["category"] == "民间文学"
    assert items[0]["region"] == "德阳市罗江区"
    assert items[0]["num"] == "SC-I-33(6)"
    assert items[2]["category"] == "传统音乐"
    assert items[3]["name"] == "四川吟诵(绵州吟诵)"


DOC_TEXT = """
一、民间文学（5项）
序号  项目编号  项目名称  申报地区或单位
1  Ⅰ—1  李调元传说  德阳市罗江区
2  Ⅰ—2  李白民间故事  绵阳市江油市
（李白民间故事）
二、传统音乐（2项）
3  Ⅱ—1  文殊院川腔梵呗唱诵  成都市文殊院
附件2
第二批省级非物质文化遗产扩展项目名录
"""


def test_parse_doc_text():
    items = parse_doc_text(DOC_TEXT, "第二批", "http://example.com/b.doc", "2009")
    assert len(items) == 3
    assert items[0]["name"] == "李调元传说"
    assert items[0]["region"] == "德阳市罗江区"
    assert items[0]["num"] == "I-1"
    assert items[0]["batch_year"] == "2009"
    assert items[1]["name"] == "李白民间故事(李白民间故事)"
    assert items[2]["category"] == "传统音乐"
