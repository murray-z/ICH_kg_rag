"""HTTP 服务：图谱浏览 API、RAG 问答与前端静态托管。

FastAPI 为可选依赖：``pip install -e ".[api]"`` 后运行 ``ichkg serve``。
前端开发期使用 Vite（默认 5173），构建产物放在 ``web/dist`` 后由本服务托管。
"""

from __future__ import annotations

import threading
from typing import Any

from ..config import ROOT
from . import graph as graph_api

_PIPELINE = None
_GRAPH = None
_INIT_LOCK = threading.RLock()


def _get_graph():
    global _GRAPH
    if _GRAPH is None:
        with _INIT_LOCK:
            if _GRAPH is None:
                from ..rag.index import GraphIndex

                _GRAPH = GraphIndex()
    return _GRAPH


def _get_pipeline():
    global _PIPELINE
    if _PIPELINE is None:
        with _INIT_LOCK:
            if _PIPELINE is None:
                from ..rag import RagPipeline

                # 配置了 DASHSCOPE_API_KEY 时启用大模型；未配置则自动回退到离线模板流程。
                _PIPELINE = RagPipeline(graph=_get_graph(), use_llm=True)
    return _PIPELINE


def create_app():
    from fastapi import FastAPI, HTTPException, Query
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    app = FastAPI(title="ICH-KG-RAG", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/stats")
    def stats() -> dict[str, Any]:
        return graph_api.stats(_get_graph())

    @app.get("/api/graph/overview")
    def overview(
        layer: str = Query("line", pattern="^(line|project|region)$"),
        line: str = "",
    ) -> dict[str, Any]:
        return graph_api.overview(_get_graph(), layer, line)

    @app.get("/api/graph/node/{node_id}")
    def node(node_id: str) -> dict[str, Any]:
        payload = graph_api.node_detail(_get_graph(), node_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="node not found")
        return payload

    @app.get("/api/graph/neighbors/{node_id}")
    def neighbors(
        node_id: str,
        depth: int = Query(1, ge=1, le=2),
        limit: int = Query(60, ge=1, le=200),
    ) -> dict[str, Any]:
        return graph_api.neighbors(_get_graph(), node_id, depth, limit)

    @app.get("/api/graph/path")
    def path(source: str, target: str) -> dict[str, Any]:
        return graph_api.shortest_path(_get_graph(), source, target)

    @app.get("/api/search")
    def search(q: str = "", limit: int = Query(20, ge=1, le=50)) -> dict[str, Any]:
        return {"query": q, "results": graph_api.search(_get_graph(), q, limit)}

    @app.post("/api/chat")
    @app.post("/chat")
    def chat(payload: dict[str, Any]) -> dict[str, Any]:
        question = str(payload.get("question") or "").strip()
        if not question:
            raise HTTPException(status_code=400, detail="question is required")
        return _get_pipeline().answer(question).to_dict()

    dist = ROOT / "web" / "dist"
    if (dist / "index.html").exists():
        dist_root = dist.resolve()
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            # 未知 API 路由不能回退到 index.html，否则客户端会拿到 200 HTML。
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = (dist_root / full_path).resolve()
            try:
                candidate.relative_to(dist_root)
            except ValueError:
                # 阻止 ../ 或 URL 编码的路径穿越读取 dist 之外的文件。
                raise HTTPException(status_code=404, detail="Not Found")
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_root / "index.html")

    else:

        @app.get("/")
        def root() -> dict[str, str]:
            return {
                "service": "ICH-KG-RAG",
                "message": "前端尚未构建，请先在 web/ 下运行 npm install && npm run build",
            }

    return app
