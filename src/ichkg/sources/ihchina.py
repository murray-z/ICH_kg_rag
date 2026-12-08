"""中国非物质文化遗产网（ihchina.cn）适配器。

项目名录：/getProject.html?category_id=16
代表性传承人：/art/representative.html
两个接口均返回 JSON，单页最多 100 条。
"""

from __future__ import annotations

import json
from abc import abstractmethod

from ..models import Record
from ..normalize import html_to_text, parse_batch, stable_key
from .base import BaseAdapter, CrawlResult

BASE_URL = "https://www.ihchina.cn"
PAGE_SIZE = 100


class _IhchinaAdapter(BaseAdapter):
    endpoint = ""
    output_name = ""
    max_pages = 100

    def crawl(self) -> CrawlResult:
        items: list[dict] = []
        total = 0
        page = 1

        while page <= self.max_pages:
            sep = "&" if "?" in self.endpoint else "?"
            url = f"{BASE_URL}{self.endpoint}{sep}limit={PAGE_SIZE}&p={page}"
            download = self.fetcher.download(
                self.source_id, url, filename=f"page_{page:03d}.json"
            )
            data = json.loads(download.content.decode("utf-8"))
            batch = data.get("list") or []
            total = int(data.get("total") or total)
            items.extend(batch)
            if not batch or len(items) >= total:
                break
            page += 1

        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / f"{self.output_name}.jsonl").open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(self.clean(item), ensure_ascii=False) + "\n")

        self.catalog.clear_source_records(self.source_id)
        for item in items:
            self.catalog.upsert_record(self.to_record(item))
        self.catalog.commit()

        return CrawlResult(
            source_id=self.source_id,
            files=page,
            records=len(items),
            extra={"total": total, "pages": page},
        )

    def clean(self, item: dict) -> dict:
        return item

    @abstractmethod
    def to_record(self, item: dict) -> Record:
        raise NotImplementedError


class IhchinaProjectsAdapter(_IhchinaAdapter):
    source_id = "ihchina_projects"
    endpoint = "/getProject.html?category_id=16"
    output_name = "projects"

    def clean(self, item: dict) -> dict:
        cleaned = dict(item)
        cleaned["content"] = html_to_text(item.get("content", ""))
        for key in ("img_group", "video", "img_video", "upvideo", "playtype"):
            cleaned.pop(key, None)
        return cleaned

    def to_record(self, item: dict) -> Record:
        cleaned = self.clean(item)
        name = item.get("title", "")
        return Record(
            source_id=self.source_id,
            record_key=stable_key("非遗项目", str(item.get("id", "")), name),
            name=name,
            category=html_to_text(item.get("type", "")),
            batch=parse_batch(html_to_text(item.get("rx_time", ""))),
            region=html_to_text(item.get("province", "")),
            protection_unit=html_to_text(item.get("protect_unit", "")),
            project_type=html_to_text(item.get("cate", "")),
            payload={
                "id": item.get("id", ""),
                "num": item.get("num", ""),
                "auto_id": item.get("auto_id", ""),
                "type": item.get("type", ""),
                "cate": item.get("cate", ""),
                "rx_time": html_to_text(item.get("rx_time", "")),
                "province": item.get("province", ""),
                "protect_unit": item.get("protect_unit", ""),
                "content": cleaned["content"],
                "source_url": f"{BASE_URL}/project_details/{item.get('id', '')}.html",
            },
        )


class IhchinaInheritorsAdapter(_IhchinaAdapter):
    source_id = "ihchina_inheritors"
    endpoint = "/art/representative.html"
    output_name = "inheritors"

    def to_record(self, item: dict) -> Record:
        name = item.get("title", "")
        return Record(
            source_id=self.source_id,
            record_key=stable_key("传承人", str(item.get("id", "")), name),
            name=name,
            category=html_to_text(item.get("type", "")),
            batch=parse_batch(html_to_text(item.get("rx_time", ""))),
            region=html_to_text(item.get("province", "")),
            project_type="传承人",
            payload={
                "id": item.get("id", ""),
                "num": item.get("num", ""),
                "sex": item.get("sex", ""),
                "nation": item.get("nation", ""),
                "type": item.get("type", ""),
                "project_num": item.get("project_num", ""),
                "project": item.get("project", ""),
                "rx_time": html_to_text(item.get("rx_time", "")),
                "province": item.get("province", ""),
                "source_url": f"{BASE_URL}/ccr_detail/{item.get('id', '')}.html",
            },
        )
