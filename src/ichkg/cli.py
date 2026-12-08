"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .catalog import Catalog
from .config import get_source, load_settings, load_sources
from .fetch import Fetcher
from .logging_utils import setup_logging
from .sources import build_adapter


def _cmd_init(args: argparse.Namespace) -> int:
    settings = load_settings()
    with Catalog(settings.catalog_db) as catalog:
        print(json.dumps(catalog.stats(), ensure_ascii=False, indent=2))
    return 0


def _cmd_sources(args: argparse.Namespace) -> int:
    for spec in load_sources():
        mark = "启用" if spec.enabled else "停用"
        print(f"[{mark}] {spec.id:<22} {spec.kind:<12} {spec.name}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    settings = load_settings()
    with Catalog(settings.catalog_db) as catalog:
        print(json.dumps(catalog.stats(), ensure_ascii=False, indent=2))
    return 0


def _cmd_crawl(args: argparse.Namespace) -> int:
    settings = load_settings()
    spec = get_source(args.source_id)
    if not spec.enabled:
        print(f"数据源 {spec.id} 未启用，请先在 config/sources.yaml 中开启", file=sys.stderr)
        return 2

    with Catalog(settings.catalog_db) as catalog:
        run_id = catalog.start_run(spec.id)
        fetcher = Fetcher(settings, catalog)
        try:
            adapter = build_adapter(spec, settings, fetcher, catalog)
            result = adapter.crawl()
            catalog.finish_run(run_id, "ok", result.as_dict())
            print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:  # noqa: BLE001
            catalog.finish_run(run_id, "error", error=str(exc))
            raise
        finally:
            fetcher.close()


def _cmd_clean(args: argparse.Namespace) -> int:
    from .kg.clean import run_clean

    report = run_clean(load_settings())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_quality(args: argparse.Namespace) -> int:
    from .kg.quality import write_quality_report

    result = write_quality_report(load_settings())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] != "fail" else 1


def _cmd_eval(_: argparse.Namespace) -> int:
    from .kg.evalbuild import write_eval_set

    result = write_eval_set(load_settings())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_graph(_: argparse.Namespace) -> int:
    from .kg.graph import write_graph

    result = write_graph(load_settings())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["acceptance"]["pass"] else 1


def _cmd_ask(args: argparse.Namespace) -> int:
    from .rag.pipeline import RagPipeline

    use_llm = not getattr(args, "no_llm", False)
    result = RagPipeline(use_llm=use_llm).answer(args.question)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if not result.refused else 1


def _cmd_rag(args: argparse.Namespace) -> int:
    from .rag.pipeline import evaluate

    report = evaluate(
        limit=args.limit,
        use_llm=getattr(args, "llm", False),
        mode=getattr(args, "mode", "full"),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["acceptance"]["pass"] else 1


def _cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print('缺少依赖，请先安装: pip install -e ".[api]"', file=sys.stderr)
        return 2
    from .api import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ichkg", description="蜀道非遗知识图谱与 RAG 问答")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="初始化数据目录与采集目录库")
    sub.add_parser("sources", help="列出登记的数据源")
    sub.add_parser("status", help="查看采集统计")
    sub.add_parser("version", help="显示版本")

    crawl = sub.add_parser("crawl", help="采集指定数据源")
    crawl.add_argument("source_id")

    sub.add_parser("clean", help="字段清洗、实体去重与跨源对齐")
    sub.add_parser("quality", help="生成数据质量报告")
    sub.add_parser("eval", help="构建问答评测集")
    sub.add_parser("graph", help="构建知识图谱并导出 nodes.csv/edges.csv")

    ask = sub.add_parser("ask", help="检索图谱与文本证据并回答单个问题")
    ask.add_argument("question")
    ask.add_argument(
        "--no-llm",
        action="store_true",
        help="禁用百炼大模型，仅使用离线模板与规则流程",
    )

    rag = sub.add_parser("rag", help="运行评测集上的 RAG 流水线并输出报告")
    rag.add_argument("--limit", type=int, default=None, help="仅评测前 N 题")
    rag.add_argument(
        "--llm",
        action="store_true",
        help="启用百炼大模型（默认离线可复现；大规模评测建议保持关闭）",
    )
    rag.add_argument(
        "--mode",
        default="full",
        choices=[
            "full", "kg_only", "bm25_only", "no_linked",
            "no_selfcheck", "no_numeric", "pure_llm",
        ],
        help="评测模式：完整流程或单模块消融/基线",
    )

    serve = sub.add_parser("serve", help="启动 HTTP 服务")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()
    setup_logging(settings.log_level)

    handlers = {
        "init": _cmd_init,
        "sources": _cmd_sources,
        "status": _cmd_status,
        "crawl": _cmd_crawl,
        "clean": _cmd_clean,
        "quality": _cmd_quality,
        "eval": _cmd_eval,
        "graph": _cmd_graph,
        "ask": _cmd_ask,
        "rag": _cmd_rag,
        "serve": _cmd_serve,
        "version": lambda _: (print(__version__), 0)[1],
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
