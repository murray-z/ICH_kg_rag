from ichkg.sources.guangyuan import parse_tables

HTML = """
<div>
  <p>一、民间文学（2项）</p>
  <table>
    <tr><td>一、民间文学（2项）</td></tr>
    <tr><th>序号</th><th>编号</th><th>项目名称</th><th>申报、保护责任单位</th></tr>
    <tr><td>1</td><td>Ⅰ-1</td><td>武则天传说</td><td>皇泽寺博物馆</td></tr>
    <tr><td>2</td><td>Ⅰ-2</td><td>董永传说</td><td>苍溪县龙山镇</td></tr>
  </table>
  <table>
    <tr><th>序号</th><th>项目名称</th><th>申报地区或单位</th></tr>
    <tr><td>1</td><td>李家班杂技</td><td>苍溪县</td></tr>
  </table>
</div>
"""


def test_parse_tables():
    items = parse_tables(HTML, "第六批", "http://example.com")
    assert len(items) == 3
    assert items[0]["name"] == "武则天传说"
    assert items[0]["category"] == "民间文学"
    assert items[0]["region"] == "皇泽寺博物馆"
    assert items[2]["name"] == "李家班杂技"
    assert items[2]["category"] == ""
    assert items[2]["region"] == "苍溪县"


def test_parse_tables_ignores_empty_rows():
    html = "<table><tr><th>序号</th><th>项目名称</th></tr><tr><td>1</td><td></td></tr></table>"
    assert parse_tables(html, "第七批", "http://example.com") == []


def test_parse_tables_uses_paragraph_category():
    html = """
    <p>四、民俗（1项）</p>
    <table>
      <tr><th>序号</th><th>项目名称</th><th>申报地区或单位</th></tr>
      <tr><td>1</td><td>川北知客</td><td>昭化区</td></tr>
    </table>
    """
    items = parse_tables(html, "第七批", "http://example.com")
    assert items[0]["name"] == "川北知客"
    assert items[0]["category"] == "民俗"


def test_parse_tables_expands_rowspan_region():
    html = """
    <table>
      <tr><th>序号</th><th>编号</th><th>项目名称</th><th>申报、保护责任单位</th></tr>
      <tr><td>1</td><td>Ⅷ-1</td><td>朝天手工核桃饼制作技艺</td>
          <td rowspan="2">朝天区文化馆</td></tr>
      <tr><td>2</td><td>Ⅷ-2</td><td>中子月饼制作技艺</td></tr>
      <tr><td>3</td><td>Ⅷ-3</td><td>青川灰搅团制作技艺</td>
          <td rowspan="2">青川县文化馆</td></tr>
      <tr><td>4</td><td>Ⅷ-4</td><td>青溪豆腐制作技艺</td></tr>
    </table>
    """
    items = parse_tables(html, "第六批", "http://example.com")
    regions = {item["name"]: item["region"] for item in items}
    assert regions["中子月饼制作技艺"] == "朝天区文化馆"
    assert regions["青溪豆腐制作技艺"] == "青川县文化馆"


def test_parse_tables_merges_region_continuation_row():
    html = """
    <table>
      <tr><th>序号</th><th>项目名称</th><th>申报地区或单位</th></tr>
      <tr><td>1</td><td>川剧</td><td>成都市</td></tr>
      <tr><td></td><td></td><td>重庆市</td></tr>
    </table>
    """
    items = parse_tables(html, "第一批", "http://example.com")
    assert len(items) == 1
    assert items[0]["region"] == "成都市、重庆市"


def test_parse_tables_reuses_header_after_later_category():
    html = """
    <table>
      <tr><td>传统美术（ 2 项）</td></tr>
      <tr><th>序号</th><th>项目名称</th><th>申报地区或单位</th></tr>
      <tr><td>1</td><td>木版图画</td><td>南郑县文化馆</td></tr>
      <tr><td>传统医药（ 2 项）</td></tr>
      <tr><td>2</td><td>中医接骨</td><td>洋县文化馆</td></tr>
    </table>
    """
    items = parse_tables(html, "第三批", "http://example.com")
    assert [item["name"] for item in items] == ["木版图画", "中医接骨"]
    assert items[1]["category"] == "传统医药"


def test_parse_tables_prefers_specific_sub_name():
    html = """
    <table>
      <tr><th>序号</th><th>编号</th><th>项目名称</th><th>项目名称</th><th>申报、保护责任单位</th></tr>
      <tr><td>1</td><td>Ⅷ-1</td><td>广元传统饮食制作技艺</td>
          <td>广元蒸凉面制作技艺</td><td>广元市非物质文化遗产保护中心</td></tr>
    </table>
    """
    items = parse_tables(html, "第六批", "http://example.com")
    assert items[0]["name"] == "广元蒸凉面制作技艺"
    assert items[0]["parent_name"] == "广元传统饮食制作技艺"

