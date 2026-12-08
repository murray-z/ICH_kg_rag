from ichkg.sources.shaanxi_content import (
    _library_links,
    parse_library_detail,
    parse_list_h2,
)


def test_parse_list_h2_splits_name_and_level():
    assert parse_list_h2("定边二毛皮制作技艺  省级  编号 第六批  Ⅷ-183") == (
        "定边二毛皮制作技艺",
        "省级",
    )
    assert parse_list_h2("城固地母庙会 省级 编号 第六批 Ⅹ-83") == ("城固地母庙会", "省级")
    assert parse_list_h2("汉中面皮制作技艺") == ("汉中面皮制作技艺", "")


def test_library_links_extracts_project_cards():
    html = """
    <ul class="fabu_list_box">
      <li><a href="/home/Index/library_detail.html?id=33">
        <div class="fb_js"><h2>城固泥塑  省级  编号 第二批 Ⅶ-20</h2><p>摘要</p></div>
      </a></li>
      <li><a href="/home/Index/library.html?page=2"><h2>下一页</h2></a></li>
    </ul>
    """
    assert _library_links(html) == [
        ("https://www.sxfycc.com/home/Index/library_detail.html?id=33", "城固泥塑", "省级")
    ]


def test_parse_library_detail_separates_meta_and_body():
    html = """
    <div id="list">
      <div class="ul">
        <p>遗产类别：民间美术</p>
        <p>遗产级别：省级</p>
        <p>遗产编号：第二批Ⅶ-20</p>
        <p>申报人/申办单位：城固县文化馆</p>
        <p>城固泥塑起源于我国新石器时代，主要分布在宝山镇一带。</p>
        <p>其作品以神佛塑像为代表，是陕南农耕生活的缩影。</p>
      </div>
    </div>
    """
    content, meta = parse_library_detail(html)
    assert "城固泥塑起源于" in content
    assert "遗产类别" not in content
    assert meta["遗产级别"] == "省级"
    assert meta["申报人/申办单位"] == "城固县文化馆"
