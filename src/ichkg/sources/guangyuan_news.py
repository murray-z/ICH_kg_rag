"""广元新闻网非物质文化遗产报道正文源。

广元新闻网（gyxww.cn）站内检索可返回“非遗”“蜀道文化”等主题的报道与专题文章，
其中部分文章对广元市级非遗项目的源流、技艺与传承人作了较完整的介绍，可作为
广元市级项目正文的补充层。

只产出 ``contents.jsonl``，不做项目对齐；匹配与合并由清洗层完成。
"""

from __future__ import annotations

import json
import re
from urllib.parse import quote

from .base import BaseAdapter, CrawlResult

GYXWW_BASE = "http://www.gyxww.cn"
GYXWW_SEARCH = f"{GYXWW_BASE}/search/"
SEARCH_QUERIES = ("非遗", "非物质文化遗产", "蜀道文化", "民俗")
MAX_PAGES = 10

# 名录公布、公示通知与节庆活动报道只有清单或活动场面，不含项目介绍，不作为正文
_SKIP_TITLE_WORDS = (
    "名录", "公布", "公示", "通知",
    "喜报", "元宵", "新春", "年味", "闹元宵", "展演", "宣传周", "集市", "启幕", "开幕",
)


def _search_links(html: str, base: str = GYXWW_BASE) -> list[tuple[str, str]]:
    """解析检索结果，返回 (url, 标题)，按标题去重。"""
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(
        r'<div class="title"><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S
    ):
        url = match.group(1)
        title = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        if not title or title in seen or not url.endswith(".html"):
            continue
        seen.add(title)
        if url.startswith("/"):
            url = base + url
        links.append((url, title))
    return links


def parse_article(html: str) -> str:
    """提取 div.articleContent 正文，去掉编辑署名与空白。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    box = soup.find("div", class_="articleContent")
    if box is None:
        return ""
    for node in box.find_all(["script", "style"]):
        node.decompose()
    text = re.sub(r"\s+", " ", box.get_text("", strip=True)).strip()
    text = re.sub(r"(责任编辑|审核|编辑)[:：].{0,30}$", "", text).strip()
    return text


class GuangyuanNewsContentAdapter(BaseAdapter):
    source_id = "guangyuan_news_content"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        links: dict[str, str] = {}
        seen_titles: set[str] = set()
        files = 0
        skipped = 0

        for query in SEARCH_QUERIES:
            for page in range(1, MAX_PAGES + 1):
                url = f"{GYXWW_SEARCH}?search_text={quote(query)}&page={page}"
                try:
                    download = self.fetcher.download(
                        self.source_id,
                        url,
                        filename=f"search_{quote(query)}_{page}.html",
                    )
                except RuntimeError:
                    skipped += 1
                    continue
                files += 1
                page_links = _search_links(
                    download.content.decode("utf-8", "ignore")
                )
                if not page_links:
                    break
                before = len(links)
                for link, title in page_links:
                    if title in seen_titles:
                        continue
                    seen_titles.add(title)
                    links.setdefault(link, title)
                if len(links) == before:
                    break

        records: list[dict] = []
        for url, title in links.items():
            if any(word in title for word in _SKIP_TITLE_WORDS):
                skipped += 1
                continue
            article_id = url.rsplit("/", 1)[-1].removesuffix(".html")
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=f"article_{article_id}.html"
                )
            except RuntimeError:
                skipped += 1
                continue
            files += 1
            content = parse_article(download.content.decode("utf-8", "ignore"))
            if len(content) < 120:
                skipped += 1
                continue
            records.append(
                {
                    "source": "gyxww",
                    "region": "",
                    "source_url": url,
                    "title": title,
                    "name": title,
                    "content": content,
                }
            )

        with (out_dir / "contents.jsonl").open("w", encoding="utf-8") as fh:
            for record in records:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        return CrawlResult(
            source_id=self.source_id,
            files=files,
            records=len(records),
            skipped=skipped,
            extra={"article_links": len(links)},
        )
