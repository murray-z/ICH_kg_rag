"""陕西省非物质文化遗产网“非遗智库”项目介绍正文源。

陕西省非物质文化遗产网（sxfycc.com）的“非遗智库”栏目按项目收录遗产类别、
级别、编号、申报单位与项目介绍正文，覆盖国家级、省级、市级项目，可用于为
汉中等地市未公开简介的市级项目补充正文。

只产出 ``contents.jsonl``，不做项目对齐；匹配与合并由清洗层完成。
"""

from __future__ import annotations

import json
import re

from .base import BaseAdapter, CrawlResult

SXFYC_BASE = "https://www.sxfycc.com"
SXFYC_LIB = f"{SXFYC_BASE}/home/Index/library.html"
SXFYC_PAGES = 60

# 详情页正文前的元信息行，解析时单独抽取，不计入项目正文
_META_PREFIXES = ("遗产类别", "遗产级别", "遗产编号", "申报人/申办单位", "申报单位")

_LEVELS = ("国家级", "省级", "市级", "县级")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u3000", " ")).strip()


def parse_list_h2(text: str) -> tuple[str, str]:
    """解析列表标题，返回 (项目名, 级别)。

    列表标题形如“定边二毛皮制作技艺  省级  编号 第六批  Ⅷ-183”。
    """
    text = _clean(text)
    level = ""
    for item in _LEVELS:
        if re.search(rf"\s{item}\s", f" {text} "):
            level = item
            break
    name = re.split(r"\s+(?:" + "|".join(_LEVELS) + r")\s", text)[0].strip()
    return name, level


def _library_links(html: str) -> list[tuple[str, str, str]]:
    """提取列表页的项目链接，返回 (url, 项目名, 级别)。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    links: list[tuple[str, str, str]] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if "library_detail.html?id=" not in href:
            continue
        heading = anchor.find("h2")
        if heading is None:
            continue
        name, level = parse_list_h2(heading.get_text("", strip=True))
        if not name:
            continue
        url = href if href.startswith("http") else SXFYC_BASE + href
        links.append((url, name, level))
    return links


def parse_library_detail(html: str) -> tuple[str, dict[str, str]]:
    """提取详情页 div#list 中的正文与元信息，返回 (正文, 元信息)。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    container = None
    node = soup.find("div", id="list")
    if node is not None:
        container = node.find("div", class_="ul") or node
    if container is None:
        return "", {}

    meta: dict[str, str] = {}
    body: list[str] = []
    for paragraph in container.find_all("p"):
        text = _clean(paragraph.get_text("", strip=True))
        if not text:
            continue
        prefix = next((item for item in _META_PREFIXES if text.startswith(item)), "")
        if prefix:
            _, _, value = text.partition("：")
            if not value:
                _, _, value = text.partition(":")
            meta[prefix] = value.strip()
            continue
        body.append(text)
    return _clean(" ".join(body)), meta


class ShaanxiContentAdapter(BaseAdapter):
    source_id = "shaanxi_sxfycc_content"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        links: dict[str, tuple[str, str]] = {}
        files = 0
        skipped = 0

        for page in range(1, SXFYC_PAGES + 1):
            url = SXFYC_LIB if page == 1 else f"{SXFYC_LIB}?page={page}"
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=f"list_{page}.html"
                )
            except RuntimeError:
                skipped += 1
                continue
            files += 1
            for link, name, level in _library_links(
                download.content.decode("utf-8", "ignore")
            ):
                links.setdefault(link, (name, level))

        records: list[dict] = []
        for url, (listed_name, listed_level) in links.items():
            detail_id = url.rsplit("=", 1)[-1]
            try:
                download = self.fetcher.download(
                    self.source_id, url, filename=f"detail_{detail_id}.html"
                )
            except RuntimeError:
                skipped += 1
                continue
            files += 1
            content, meta = parse_library_detail(
                download.content.decode("utf-8", "ignore")
            )
            if len(content) < 120:
                skipped += 1
                continue
            records.append(
                {
                    "source": "sxfycc",
                    "region": "",
                    "source_url": url,
                    "title": listed_name,
                    "name": listed_name,
                    "level": meta.get("遗产级别", "") or listed_level,
                    "category": meta.get("遗产类别", ""),
                    "declaration_unit": meta.get("申报人/申办单位", "")
                    or meta.get("申报单位", ""),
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
