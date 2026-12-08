from ichkg.sources.guangyuan_news import _search_links, parse_article


def test_search_links_dedupes_mirror_copies():
    html = """
    <div class="list_item_left fl">
      <div class="title"><a href="http://www.gyxww.cn/news/2025-10-27/uncof.html">麻柳刺绣 针尖上的千年诗行</a></div>
      <div class="time">2025-10-27</div>
    </div>
    <div class="list_item_left fl">
      <div class="title"><a href="http://www.gyxww.cn/folder1/2025-10-27/uncof.html">麻柳刺绣 针尖上的千年诗行</a></div>
    </div>
    <div class="title"><a href="/folder1/2026-04-16/hA3hT.html">非遗“新掌门”丨麻柳刺绣的传承之路</a></div>
    """
    links = _search_links(html)
    assert links == [
        ("http://www.gyxww.cn/news/2025-10-27/uncof.html", "麻柳刺绣 针尖上的千年诗行"),
        (
            "http://www.gyxww.cn/folder1/2026-04-16/hA3hT.html",
            "非遗“新掌门”丨麻柳刺绣的传承之路",
        ),
    ]


def test_parse_article_extracts_body_and_drops_editor_note():
    html = """
    <div class="articleContent">
      <p>麻柳刺绣源自广元市朝天区麻柳乡，是国家级非物质文化遗产。</p>
      <p>其图案多样，花鸟鱼虫、山水人物皆可入绣，针法以挑花为主。</p>
      <p>责任编辑：张三</p>
    </div>
    """
    content = parse_article(html)
    assert "麻柳刺绣源自广元市朝天区麻柳乡" in content
    assert "针法以挑花为主" in content
    assert "责任编辑" not in content
