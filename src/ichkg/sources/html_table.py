"""名录 HTML 表格的公共解析工具。

政府名录页常见三类结构：表格内类别行、段落类别标题、以及
``rowspan``/``colspan`` 合并单元格。这里统一展开为二维网格后再取值，
并支持“只取第一张名录表”（正文表 + 扩展项目表并存时）。
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

CATEGORY_RE = re.compile(
    r"^[一二三四五六七八九十]+[、\s]*([^（(]+?)\s*[（(]\s*\d+\s*个?\s*项[）)]"
)
_CATEGORY_NO_NUM_RE = re.compile(r"^([^（(]+?)\s*[（(]\s*\d+\s*个?\s*项[）)]")
HEADING_RE = re.compile(r"^[一二三四五六七八九十]+[、\s]")
SKIP_NAMES = {"序号", "项目名称", "编号", "项目编号", "申报地区或单位", "申报、保护责任单位", "申报单位", "保护单位"}


def grid(table) -> list[list[str]]:
    """展开 rowspan/colspan，返回规整的二维单元格文本。"""
    rows: list[list[str]] = []
    active: dict[int, tuple[int, str]] = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        values: list[str] = []
        col = 0
        iterator = iter(cells)
        while True:
            if col in active:
                left, value = active[col]
                values.append(value)
                if left <= 1:
                    del active[col]
                else:
                    active[col] = (left - 1, value)
                col += 1
                continue
            try:
                cell = next(iterator)
            except StopIteration:
                break
            value = cell.get_text(" ", strip=True)
            rowspan = int(cell.get("rowspan") or 1)
            colspan = int(cell.get("colspan") or 1)
            for offset in range(colspan):
                values.append(value)
                if rowspan > 1:
                    active[col + offset] = (rowspan - 1, value)
            col += colspan
        # 补上本行仍被上方 rowspan 覆盖、但后面已无单元格的列
        while col in active:
            left, value = active[col]
            values.append(value)
            if left <= 1:
                del active[col]
            else:
                active[col] = (left - 1, value)
            col += 1
        rows.append(values)
    return rows


def category(value: str) -> str:
    """从类别行中提取类别名，兼容“一、民间文学（2项）”与“传统美术（ 2 项）”。"""
    text = value.strip()
    match = CATEGORY_RE.match(text) or _CATEGORY_NO_NUM_RE.match(text)
    return re.sub(r"\s+", "", match.group(1)) if match else ""


def clean_text(value: str) -> str:
    """去掉名录中的标记符号与所有空白，保留中文名称原样。"""
    text = re.sub(r"[★※]", "", value or "")
    return re.sub(r"\s+", "", text)


def parse_table_items(
    html: str,
    batch: str,
    source_url: str,
    *,
    batch_year: str = "",
    table_limit: int | None = None,
) -> list[dict]:
    """解析名录页中的表格，返回统一的项目字典。

    ``table_limit`` 只统计含“项目名称”表头的数据表，用于忽略元信息表
    或只取主名录、跳过扩展名录。
    """
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict] = []
    pending_category = ""
    used_tables = 0

    for block in soup.find_all(["p", "table"]):
        if block.name == "p":
            text = block.get_text("", strip=True)
            found = category(text)
            if found:
                pending_category = found
            continue

        if table_limit is not None and used_tables >= table_limit:
            continue

        table_category = pending_category
        pending_category = ""
        header: list[str] | None = None
        name_cols: list[int] = []
        num_col = None

        for values in grid(block):
            if not values:
                continue

            if len(set(values)) == 1:
                found = category(values[0])
                if found:
                    # 部分名录的后续类别不再重复表头，沿用本表已有表头
                    table_category = found
                    continue
                if values[0].strip() in SKIP_NAMES:
                    continue

            if any("项目名称" in value for value in values):
                header = values
                name_cols = [i for i, value in enumerate(values) if "项目名称" in value]
                num_col = next(
                    (i for i, value in enumerate(values) if "编号" in value), None
                )
                continue

            if header is None:
                continue

            name = ""
            for column in reversed(name_cols):
                if column < len(values) and values[column].strip():
                    name = clean_text(values[column])
                    break
            if not name and not name_cols and values:
                name = clean_text(values[0])
            if not name or name in SKIP_NAMES or HEADING_RE.match(name):
                # 地区/单位续行：把最后一列并入上一条记录
                region = clean_text(values[-1]) if values else ""
                if region and items and items[-1]["batch"] == batch and not HEADING_RE.match(region):
                    items[-1]["region"] = "、".join(
                        part for part in (items[-1]["region"], region) if part
                    )
                continue

            number = (
                clean_text(values[num_col])
                if num_col is not None and num_col < len(values)
                else ""
            )
            region = clean_text(values[-1]) if len(values) >= 2 else ""
            item = {
                "name": name,
                "category": table_category,
                "batch": batch,
                "batch_year": batch_year,
                "region": region,
                "num": number,
                "source_url": source_url,
            }
            parent = clean_text(values[name_cols[0]]) if name_cols else ""
            if parent and parent != name:
                item["parent_name"] = parent
            items.append(item)

        if any("项目名称" in value for value in (header or [])):
            used_tables += 1

    return items
