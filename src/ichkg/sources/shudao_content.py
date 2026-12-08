"""蜀道走廊项目正文补充源。

采集公开可获取的项目介绍文本，供清洗层按项目名匹配后写入走廊项目正文：

- 广元市档案馆“广元市民俗文化档案展览”（gysdag.cn）的 14 个项目简介；
- 四川省情网《四川非遗》栏目文章（scdfz.sc.gov.cn），逐页遍历列表与正文。

只产出 ``contents.jsonl``，不做项目对齐；对齐与合并由清洗层完成。
"""

from __future__ import annotations

import json
import re

from .base import BaseAdapter, CrawlResult

SCDFZ_BASE = "http://scdfz.sc.gov.cn"
GYSDAG_URL = "http://www.gysdag.cn/mswh.html"
SCDFZ_LIST = f"{SCDFZ_BASE}/scyx/scfy"
SCDFZ_PAGES = 36


def parse_gysdag(html: str) -> list[dict]:
    """解析民俗文化展览页：每个项目一个 div.text（h3 标题 + 正文 div）。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    records: list[dict] = []
    for heading in soup.find_all("h3"):
        container = heading.parent
        body = container.find("div")
        if body is None:
            continue
        content = body.get_text("", strip=True)
        if len(content) < 80:
            continue
        name = heading.get_text(strip=True)
        records.append(
            {
                "source": "gysdag",
                "region": "广元市",
                "source_url": GYSDAG_URL,
                "title": name,
                "name": name,
                "content": content,
            }
        )
    return records


def _scdfz_links(html: str) -> list[tuple[str, str]]:
    links = []
    for match in re.finditer(
        r'href="(/scyx/scfy/content_\d+)"[^>]*>(.*?)</a>', html, re.S
    ):
        title = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        links.append((SCDFZ_BASE + match.group(1), title))
    return links


def parse_scdfz_article(html: str) -> str:
    """提取正文容器 div.conTxt，去掉脚本与多余空行。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one("div.conTxt")
    if box is None:
        return ""
    for tag in box.select("script,style"):
        tag.decompose()
    text = box.get_text("\n", strip=True)
    return re.sub(r"\n{2,}", "\n", text).strip()


class ShudaoContentAdapter(BaseAdapter):
    source_id = "shudao_content"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        records: list[dict] = []
        files = 0
        skipped = 0

        gysdag = self.fetcher.download(
            self.source_id, GYSDAG_URL, filename="gysdag_mswh.html"
        )
        records.extend(parse_gysdag(gysdag.content.decode("utf-8", "ignore")))
        files += 1

        links: dict[str, str] = {}
        for page in range(1, SCDFZ_PAGES + 1):
            url = SCDFZ_LIST if page == 1 else f"{SCDFZ_LIST}_{page}"
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=f"scfy_{page}.html"
                )
            except RuntimeError:
                skipped += 1
                break
            files += 1
            page_links = _scdfz_links(download.content.decode("utf-8", "ignore"))
            for link, title in page_links:
                links.setdefault(link, title)
            if not page_links:
                break

        for url, title in links.items():
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=url.rsplit("_", 1)[-1] + ".html"
                )
            except RuntimeError:
                skipped += 1
                continue
            content = parse_scdfz_article(
                download.content.decode("utf-8", "ignore")
            )
            if len(content) >= 120:
                records.append(
                    {
                        "source": "scdfz",
                        "source_url": url,
                        "title": title,
                        "name": "",
                        "content": content,
                    }
                )
            else:
                skipped += 1

        with (out_dir / "contents.jsonl").open("w", encoding="utf-8") as fh:
            for record in records:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        return CrawlResult(
            source_id=self.source_id,
            files=files,
            records=len(records),
            skipped=skipped,
            extra={"scdfz_links": len(links)},
        )
