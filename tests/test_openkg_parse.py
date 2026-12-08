from ichkg.sources.openkg import parse_node, parse_openkg_csv, parse_relation

NODE_LINE = (
    '"(:非遗项目 {protection_unit: 清镇市文化馆, name: 苗族古歌（簪汪传）, '
    'batch: 2021(第五批), id: Ⅰ-1, category: 民间文学, '
    'region: 贵州省贵阳市清镇市, type: 扩展项目})"'
)

RELATION_LINE = (
    '"(:非遗项目 {name: 苗族古歌（簪汪传）})-[:属于]->(:类别 {name: 民间文学})"'
)


def test_parse_node():
    node = parse_node(NODE_LINE)
    assert node is not None
    assert node["type"] == "非遗项目"
    assert node["attrs"]["name"] == "苗族古歌（簪汪传）"
    assert node["attrs"]["region"] == "贵州省贵阳市清镇市"
    assert node["name"] == "苗族古歌（簪汪传）"


def test_parse_relation():
    relation = parse_relation(RELATION_LINE)
    assert relation is not None
    assert relation["rel"] == "属于"
    assert relation["start"]["name"] == "苗族古歌（簪汪传）"
    assert relation["end"]["name"] == "民间文学"


def test_relation_is_not_parsed_as_node():
    assert parse_node(RELATION_LINE) is None


def test_parse_openkg_csv_skips_markers():
    text = "\n".join(["n", NODE_LINE, NODE_LINE.replace("苗族古歌", "布洛陀"), "p", RELATION_LINE])
    nodes, relations = parse_openkg_csv(text)
    assert len(nodes) == 2
    assert len(relations) == 1
