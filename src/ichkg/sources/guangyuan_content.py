"""广元市文化广电旅游局官网项目介绍正文源。

抓取“文旅资源”栏目下的“市级/省级非物质文化遗产——项目名”系列文章，
为广元市级项目补充公开简介。文章较短，通常 120–350 字。

只产出 ``contents.jsonl``，不做项目对齐；匹配与合并由清洗层完成。
"""

from __future__ import annotations

import json
import re

from .base import BaseAdapter, CrawlResult

GYWGLJ_BASE = "https://swglj.cngy.gov.cn"
GYWGLJ_LIST = f"{GYWGLJ_BASE}/new/list/20190903113705231.html"
GYWGLJ_PAGES = 45


def _list_links(html: str) -> list[tuple[str, str]]:
    """提取列表页中的非遗项目介绍链接，返回 (url, 标题)。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    links: list[tuple[str, str]] = []
    for anchor in soup.find_all("a", href=True):
        title = anchor.get_text("", strip=True)
        if "非物质文化遗产——" not in title:
            continue
        href = anchor["href"]
        url = href if href.startswith("http") else GYWGLJ_BASE + href
        links.append((url, title))
    return links


def parse_gywglj_article(html: str) -> str:
    """提取正文容器 div.msg-content；页面脚本较多，先截取片段再解析。"""
    from bs4 import BeautifulSoup

    matched = re.search(r'<div class="msg-content">(.*?)</div>\s*</div>', html, re.S)
    if matched is None:
        return ""
    soup = BeautifulSoup(matched.group(1), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text("", strip=True)).strip()


def _level_of(title: str) -> str:
    if title.startswith("国家级"):
        return "国家级"
    if title.startswith("省级"):
        return "省级"
    if title.startswith("市级"):
        return "市级"
    return ""


class GuangyuanContentAdapter(BaseAdapter):
    source_id = "guangyuan_wglj_content"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        links: dict[str, str] = {}
        files = 0
        skipped = 0

        for page in range(1, GYWGLJ_PAGES + 1):
            url = GYWGLJ_LIST if page == 1 else f"{GYWGLJ_LIST}?page={page}"
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=f"list_{page}.html"
                )
            except RuntimeError:
                skipped += 1
                continue
            files += 1
            for link, title in _list_links(download.content.decode("utf-8", "ignore")):
                links.setdefault(link, title)

        records: list[dict] = []
        for url, title in links.items():
            try:
                download = self.fetcher.download(
                    self.source_id,
                    url,
                    filename=url.rsplit("/", 1)[-1],
                )
            except RuntimeError:
                skipped += 1
                continue
            files += 1
            content = parse_gywglj_article(download.content.decode("utf-8", "ignore"))
            if len(content) < 120:
                skipped += 1
                continue
            records.append(
                {
                    "source": "gywglj",
                    "region": "广元市",
                    "source_url": url,
                    "title": title,
                    "name": title.split("——", 1)[-1].strip(),
                    "level": _level_of(title),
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
            extra={"project_links": len(links)},
        )
