"""数据源适配器注册表。"""

from __future__ import annotations

from ..catalog import Catalog
from ..config import Settings, SourceSpec
from ..fetch import Fetcher
from .base import BaseAdapter
from .guangyuan import GuangyuanAdapter
from .guangyuan_content import GuangyuanContentAdapter
from .guangyuan_news import GuangyuanNewsContentAdapter
from .hanzhong import HanzhongAdapter
from .ihchina import IhchinaInheritorsAdapter, IhchinaProjectsAdapter
from .openkg import OpenKGAdapter
from .shaanxi_content import ShaanxiContentAdapter
from .shudao_content import ShudaoContentAdapter
from .sichuan import SichuanAdapter

ADAPTERS: dict[str, type[BaseAdapter]] = {
    OpenKGAdapter.source_id: OpenKGAdapter,
    IhchinaProjectsAdapter.source_id: IhchinaProjectsAdapter,
    IhchinaInheritorsAdapter.source_id: IhchinaInheritorsAdapter,
    GuangyuanAdapter.source_id: GuangyuanAdapter,
    HanzhongAdapter.source_id: HanzhongAdapter,
    SichuanAdapter.source_id: SichuanAdapter,
    ShudaoContentAdapter.source_id: ShudaoContentAdapter,
    GuangyuanContentAdapter.source_id: GuangyuanContentAdapter,
    GuangyuanNewsContentAdapter.source_id: GuangyuanNewsContentAdapter,
    ShaanxiContentAdapter.source_id: ShaanxiContentAdapter,
}


def build_adapter(
    spec: SourceSpec,
    settings: Settings,
    fetcher: Fetcher,
    catalog: Catalog,
) -> BaseAdapter:
    adapter_cls = ADAPTERS.get(spec.id)
    if adapter_cls is None:
        raise NotImplementedError(f"数据源 {spec.id} 的适配器尚未实现")
    return adapter_cls(spec=spec, settings=settings, fetcher=fetcher, catalog=catalog)
