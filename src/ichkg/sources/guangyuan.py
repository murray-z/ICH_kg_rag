"""广元市市级非遗名录适配器（政府信息公开页的 HTML 表格）。

名录表格有两个容易丢字段的结构：
1. 申报单位用 ``rowspan`` 合并多行，直接按行读取会让后续行丢失地区；
2. 第七批的类别标题写在表格外的 ``<p>`` 中，只读表格内部会丢失类别。
因此这里先按文档顺序遍历段落与表格，再展开 rowspan/colspan 还原完整网格。
"""

from __future__ import annotations

import json

from ..models import Record
from ..normalize import stable_key
from .base import BaseAdapter, CrawlResult
from .html_table import parse_table_items

# 已确认可访问的公示页；第六、七批之外的早期批次官网未公开名录正文
PAGES = [
    ("第六批", "http://swglj.cngy.gov.cn/New/show/20210303092414019.html"),
    ("第七批", "https://swglj.cngy.gov.cn/gongkai/show/20240417172253032.html"),
]


def parse_tables(html: str, batch: str, source_url: str) -> list[dict]:
    return parse_table_items(html, batch, source_url)


class GuangyuanAdapter(BaseAdapter):
    source_id = "guangyuan_municipal"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        all_items: list[dict] = []
        files = 0

        for batch, url in PAGES:
            download = self.fetcher.download(self.source_id, url, filename=f"{batch}.html")
            items = parse_tables(download.content.decode("utf-8", "ignore"), batch, url)
            all_items.extend(items)
            files += 1

        with (out_dir / "projects.jsonl").open("w", encoding="utf-8") as fh:
            for item in all_items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

        self.catalog.clear_source_records(self.source_id)
        for item in all_items:
            self.catalog.upsert_record(self.to_record(item))
        self.catalog.commit()

        return CrawlResult(
            source_id=self.source_id,
            files=files,
            records=len(all_items),
            extra={"batches": len(PAGES)},
        )

    def to_record(self, item: dict) -> Record:
        return Record(
            source_id=self.source_id,
            record_key=stable_key("广元市级非遗", item["name"], item["batch"], item["region"]),
            name=item["name"],
            category=item["category"],
            batch=item["batch"],
            region=item["region"],
            project_type="市级名录",
            payload=item,
        )
