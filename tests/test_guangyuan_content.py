from ichkg.sources.guangyuan_content import _level_of, _list_links, parse_gywglj_article


def test_list_links_filters_project_articles():
    html = """
    <ul>
      <li><a href="/new/show/1.html">市级非物质文化遗产——测试项目</a></li>
      <li><a href="/new/show/2.html">广元市A级旅游景区名录</a></li>
      <li><a href="https://swglj.cngy.gov.cn/new/show/3.html">省级非物质文化遗产——另一项目</a></li>
    </ul>
    """
    links = _list_links(html)
    assert links == [
        ("https://swglj.cngy.gov.cn/new/show/1.html", "市级非物质文化遗产——测试项目"),
        ("https://swglj.cngy.gov.cn/new/show/3.html", "省级非物质文化遗产——另一项目"),
    ]
    assert _level_of("市级非物质文化遗产——测试项目") == "市级"
    assert _level_of("省级非物质文化遗产——另一项目") == "省级"


def test_parse_gywglj_article_extracts_msg_content():
    html = """
    <html><body>
      <script>var x = "</div></div>";</script>
      <div class="msg-content">
        <p>测试项目流传于广元市剑阁县，已有数百年历史。</p>
        <p>其表演形式以灯阵为主，2007 年被列入省级名录。</p>
      </div>
      </div>
    </body></html>
    """
    content = parse_gywglj_article(html)
    assert "剑阁县" in content
    assert "灯阵" in content
    assert "<p>" not in content
