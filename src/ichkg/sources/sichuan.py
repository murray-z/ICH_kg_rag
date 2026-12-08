"""四川省省级非遗名录适配器。

第一批为政府网页表格；第二、三批为 Word 附件；第五批为 docx；
第六、七批为政府公报 PDF。第四批官方附件为扫描件/CEB，暂不自动采集。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from ..models import Record
from ..normalize import stable_key
from .base import BaseAdapter, CrawlResult
from .html_table import parse_table_items

SOURCES = [
    {
        "batch": "第一批",
        "kind": "html",
        "year": "2007",
        "url": "http://scdfz.sc.gov.cn/zwgk/fgwj/sjgfxwj/content_1982",
    },
    {
        "batch": "第二批",
        "kind": "doc",
        "year": "2009",
        "url": "https://www.sc.gov.cn/images/DocAnnex/2016/2/18/c4790392cee142639a1b1e2537833225.doc",
    },
    {
        "batch": "第三批",
        "kind": "doc",
        "year": "2011",
        "url": "http://www.sc.gov.cn/images/DocAnnex/2011/6/14/e0b81452b4b745af90e65251dfc52939.doc",
    },
    # 第四批: 官方附件为 CEB/扫描 PDF，无可靠文本层，暂不自动入库
    {
        "batch": "第五批",
        "kind": "docx",
        "year": "2018",
        "url": "https://www.sc.gov.cn/10462/uploadfiles/202007011957588645.docx",
    },
    {
        "batch": "第六批",
        "kind": "pdf",
        "year": "2023",
        "url": "https://www.sc.gov.cn/10462/zfwjts/2023/4/10/215704f5030646e085164a70244f6153/files/b49f773f9f2b44799a0c6862eabf53c2.pdf",
    },
    {
        "batch": "第七批",
        "kind": "pdf",
        "year": "2025",
        "url": "https://www.sc.gov.cn/10462/zfwjts/2025/12/25/8ca90d0bf1d74bcf9f733f3c1e5f3e05/files/%E5%B7%9D%E5%BA%9C%E5%87%BD342%E5%8F%B7%E5%85%AC%E5%BC%80%E7%89%88.pdf",
    },
]

_CATEGORY_RE = re.compile(r"^[一二三四五六七八九十]+[、\s]*([^（(]+?)\s*[（(]\s*\d+\s*个?\s*项[）)]")
_CODE_RE = re.compile(r"^SC\s*[-－—]\s*")
_SEQ_RE = re.compile(r"^\d+$")
_PAGE_RE = re.compile(r"^[—\-–]\s*\d+\s*[—\-–]$")
_HEADERS = {"序号", "项目编号", "项目名称", "申报地区或单位", "项目名称及申报地区或单位"}

_ITEM_LINE_RE = re.compile(r"^\s*(\d+)\s+([IVX]+)\s*[—\-–]\s*(\d+)\s+(.+)$")
_REGION_TAIL_RE = re.compile(
    r"(文化馆|文化局|文化体育局|文化体育|保护中心|文化中心|协会|研究会|委员会|管委会|"
    r"政府|旅游局|广播电视|非遗保护中心|传习所|剧团|公司|学校|医院|研究所|"
    r"街道办事处|馆|局|中心|团|所)$"
)


def _is_code(line: str) -> bool:
    return bool(_CODE_RE.match(line))


def _norm(line: str) -> str:
    return unicodedata.normalize("NFKC", line).strip()


def _clean(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def parse_pdf_text(text: str, batch: str, source_url: str) -> list[dict]:
    lines = [_norm(line) for line in text.splitlines()]
    lines = [line for line in lines if line]

    items: list[dict] = []
    category = ""
    index = 0
    while index < len(lines):
        line = lines[index]

        match = _CATEGORY_RE.match(line)
        if match:
            category = re.sub(r"\s+", "", match.group(1))
            index += 1
            continue

        if not _is_code(line):
            index += 1
            continue

        code = line
        index += 1
        if index >= len(lines):
            break
        name = lines[index]
        index += 1

        regions: list[str] = []
        while index < len(lines):
            nxt = lines[index]
            if (
                _is_code(nxt)
                or _CATEGORY_RE.match(nxt)
                or _SEQ_RE.match(nxt)
                or _PAGE_RE.match(nxt)
                or nxt in _HEADERS
            ):
                break
            regions.append(nxt)
            index += 1

        if not name or name in _HEADERS:
            continue
        items.append(
            {
                "name": name,
                "category": category,
                "batch": batch,
                "region": "、".join(regions),
                "num": code,
                "source_url": source_url,
            }
        )
    return items


def parse_doc_text(text: str, batch: str, source_url: str, batch_year: str = "") -> list[dict]:
    """解析 column 对齐的 Word 纯文本（第二批 137 项）。"""
    lines = [_norm(line) for line in text.splitlines()]
    items: list[dict] = []
    category = ""
    current: dict | None = None

    for line in lines:
        if not line:
            continue
        if "扩展项目名录" in line:
            break
        match = _CATEGORY_RE.match(line)
        if match:
            category = re.sub(r"\s+", "", match.group(1))
            continue
        if "项目名称" in line and "序号" in line:
            continue

        match = _ITEM_LINE_RE.match(line)
        if match:
            rest = match.group(4).strip()
            parts = [_clean(part) for part in re.split(r"\s{2,}", rest) if part.strip()]
            if not parts:
                continue
            current = {
                "name": parts[0],
                "category": category,
                "batch": batch,
                "batch_year": batch_year,
                "region": "、".join(parts[1:]),
                "num": f"{match.group(2)}-{match.group(3)}",
                "source_url": source_url,
            }
            items.append(current)
            continue

        if current is None:
            continue
        for part in re.split(r"\s{2,}", line):
            part = _clean(part)
            if not part:
                continue
            if part.startswith(("（", "(")) or not _REGION_TAIL_RE.search(part):
                current["name"] += part
            else:
                current["region"] = "、".join(
                    value for value in (current["region"], part) if value
                )
    return items


def _textutil(content: bytes, suffix: str, target: str) -> str:
    """调用 macOS textutil 将 .doc/.docx 转为 txt 或 html。"""
    executable = shutil.which("textutil")
    if not executable:
        raise RuntimeError("解析 Word 附件需要 macOS textutil 命令")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / f"input{suffix}"
        output = Path(tmp) / f"output.{target}"
        source.write_bytes(content)
        subprocess.run(
            [executable, "-convert", target, "-encoding", "UTF-8", str(source), "-output", str(output)],
            check=True,
            capture_output=True,
        )
        return output.read_text(encoding="utf-8", errors="ignore")


def _extract_text(pdf_bytes: bytes) -> str:
    import fitz  # PyMuPDF

    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    return "\n".join(page.get_text() for page in document)


def parse_source(source: dict, content: bytes) -> list[dict]:
    batch = source["batch"]
    url = source["url"]
    year = source.get("year", "")
    kind = source["kind"]

    if kind == "html":
        return parse_table_items(content.decode("utf-8", "ignore"), batch, url, batch_year=year)
    if kind == "doc" and batch == "第二批":
        return parse_doc_text(_textutil(content, ".doc", "txt"), batch, url, year)
    if kind in {"doc", "docx"}:
        html = _textutil(content, f".{kind}", "html")
        return parse_table_items(html, batch, url, batch_year=year, table_limit=1)
    if kind == "pdf":
        return parse_pdf_text(_extract_text(content), batch, url)
    raise ValueError(f"不支持的来源类型: {kind}")


class SichuanAdapter(BaseAdapter):
    source_id = "scgov_provincial"

    def crawl(self) -> CrawlResult:
        out_dir = self.settings.processed_dir / self.source_id
        out_dir.mkdir(parents=True, exist_ok=True)

        all_items: list[dict] = []
        files = 0
        for source in SOURCES:
            suffix = {"html": ".html", "doc": ".doc", "docx": ".docx", "pdf": ".pdf"}[source["kind"]]
            download = self.fetcher.download(
                self.source_id, source["url"], filename=f"{source['batch']}{suffix}"
            )
            all_items.extend(parse_source(source, download.content))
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
            extra={"batches": len(SOURCES)},
        )

    def to_record(self, item: dict) -> Record:
        return Record(
            source_id=self.source_id,
            record_key=stable_key("四川省级非遗", item["name"], item["batch"], item["region"]),
            name=item["name"],
            category=item["category"],
            batch=item["batch"],
            region=item["region"],
            project_type="省级名录",
            payload=item,
        )
