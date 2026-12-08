from .base import BaseAdapter, CrawlResult
from .registry import ADAPTERS, build_adapter

__all__ = ["ADAPTERS", "BaseAdapter", "CrawlResult", "build_adapter"]
