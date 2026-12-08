"""数据源适配器基类。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..catalog import Catalog
from ..config import Settings, SourceSpec
from ..fetch import Fetcher


@dataclass
class CrawlResult:
    source_id: str
    files: int = 0
    records: int = 0
    skipped: int = 0
    extra: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "files": self.files,
            "records": self.records,
            "skipped": self.skipped,
            **self.extra,
        }


class BaseAdapter(ABC):
    source_id: str = ""

    def __init__(
        self,
        spec: SourceSpec,
        settings: Settings,
        fetcher: Fetcher,
        catalog: Catalog,
    ):
        self.spec = spec
        self.settings = settings
        self.fetcher = fetcher
        self.catalog = catalog

    @abstractmethod
    def crawl(self) -> CrawlResult:
        """执行采集，返回统计结果。"""
