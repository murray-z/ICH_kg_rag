"""文本归一化工具。"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata

_BRACKETS = "（）()【】[]《》<>「」『』·・,，、;；:："


def normalize_width(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def normalize_name(name: str) -> str:
    """用于实体对齐的归一化名称，保留中文与字母数字。"""
    text = normalize_width(name).strip().lower()
    text = re.sub(r"\s+", "", text)
    return text.translate({ord(ch): None for ch in _BRACKETS})


def stable_key(*parts: str) -> str:
    raw = "|".join(normalize_name(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def parse_batch(text: str) -> str:
    """从“2021(第五批)”中提取批次。"""
    match = re.search(r"(第[一二三四五六七八九十]+批)", normalize_width(text))
    return match.group(1) if match else normalize_width(text).strip()


def html_to_text(text: str) -> str:
    """去除 HTML 标签与实体，保留段落换行。"""
    value = html.unescape(text or "")
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    value = re.sub(r"</p\s*>", "\n", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    value = value.replace("\u3000", " ").replace("\xa0", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = "\n".join(line.strip() for line in value.splitlines())
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()
