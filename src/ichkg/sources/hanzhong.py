"""汉中市市级非遗名录适配器（汉中市人民政府公开文件）。

第一、三、四、五批为表格，第二批为逐条段落文本。
"""

from __future__ import annotations

import json
import re
import unicodedata

from ..models import Record
from ..normalize import stable_key
from .base import BaseAdapter, CrawlResult
from .html_table import category as parse_category
from .html_table import parse_table_items

PAGES = [
    ("第一批", "http://www.hanzhong.gov.cn/hzszf/zwgk/zfwj/szfwj/hzfwj/201410/t20141018_20836.shtml", "2008", "table"),
    ("第二批", "http://www.hanzhong.gov.cn/hzszf/zwgk/zfwj/szfwj/hzfwj/201410/t20141018_20978.shtml", "2010", "paragraph"),
    ("第三批", "http://www.hanzhong.gov.cn/hzszf/zwgk/zfwj/szfwj/hzfwj/201410/t20141018_21120.shtml", "2013", "table"),
    ("第四批", "http://www.hanzhong.gov.cn/hzszf/zwgk/zfwj/szfwj/hzfwj/201506/t20150610_201013.shtml", "2015", "table"),
    ("第五批", "http://www.hanzhong.gov.cn/hzszf/zwgk/zfwj/szfwj/hzfwj/201705/t20170527_408338.shtml", "2017", "table"),
]

_ITEM_RE = re.compile(r"^(\d+)\s*([IVX]+)\s*[—\-–]\s*(\d+)\s*(.+)$")
_PLACES = (
    "汉中市", "汉台区", "南郑县", "城固县", "洋县", "西乡县", "勉县",
    "宁强县", "略阳县", "镇巴县", "留坝县", "佛坪县", "陕西省",
    "市非遗保护中心", "市群众艺术馆", "市民间文艺家协会", "市文化馆",
    "市艺术馆",
)


def _clean(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def parse_paragraph_items(
    paragraphs: list[str], batch: str, source_url: str, batch_year: str = ""
) -> list[dict]:
    """解析“序号+编号+名称+单位”连写的段落（第二批）。"""
    items: list[dict] = []
    category = ""
    for raw in paragraphs:
        text = unicodedata.normalize("NFKC", raw).strip()
        if not text:
            continue
        match = parse_category(text)
        if match:
            category = match
            continue

        match = _ITEM_RE.match(_clean(text))
        if not match:
            continue
        rest = match.group(4)
        # 名称与申报单位连写时，取最早出现的行政区/单位名作为分界。
        # 位置 0 视为名称的一部分（如“勉县长沟河莲花灯勉县文化馆”）。
        starts = [rest.find(place, 1) for place in _PLACES]
        starts = [pos for pos in starts if pos > 0]
        if starts:
            index = min(starts)
            name, region = rest[:index], rest[index:]
        else:
            name, region = rest, ""
        if not name:
            continue
        items.append(
            {
                "name": name,
                "category": category,
                "batch": batch,
                "batch_year": batch_year,
                "region": region,
                "num": f"{match.group(2)}-{match.group(3)}",
                "source_url": source_url,
            }
        )
    return items


def _paragraphs(html: str) -> list[str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    return [p.get_text("", strip=True) for p in soup.find_all("p") if p.get_text(strip=True)]


class HanzhongAdapter(BaseAdapter):
    source_id = "hanzhong_municipal"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)

        all_items: list[dict] = []
        for batch, url, year, kind in PAGES:
            download = self.fetcher.download(self.source_id, url, filename=f"{batch}.html")
            html = download.content.decode("utf-8", "ignore")
            if kind == "paragraph":
                items = parse_paragraph_items(_paragraphs(html), batch, url, year)
            else:
                items = parse_table_items(html, batch, url, batch_year=year)
            all_items.extend(items)

        with (out_dir / "projects.jsonl").open("w", encoding="utf-8") as fh:
            for item in all_items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

        self.catalog.clear_source_records(self.source_id)
        for item in all_items:
            self.catalog.upsert_record(self.to_record(item))
        self.catalog.commit()

        return CrawlResult(
            source_id=self.source_id,
            files=len(PAGES),
            records=len(all_items),
            extra={"batches": len(PAGES)},
        )

    def to_record(self, item: dict) -> Record:
        return Record(
            source_id=self.source_id,
            record_key=stable_key("汉中市级非遗", item["name"], item["batch"], item["region"]),
            name=item["name"],
            category=item["category"],
            batch=item["batch"],
            region=item["region"],
            project_type="市级名录",
            payload=item,
        )
