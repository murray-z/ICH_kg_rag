"""HTTP 采集器：限速、robots、重试与快照。"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..catalog import Catalog
from ..config import Settings
from ..models import SnapshotInfo
from .rate_limit import HostRateLimiter
from .robots import RobotsChecker

logger = logging.getLogger(__name__)


@dataclass
class DownloadResult:
    path: Path
    info: SnapshotInfo
    content: bytes
    snapshot_id: int | None = None


class Fetcher:
    def __init__(
        self,
        settings: Settings,
        catalog: Catalog | None = None,
        client: httpx.Client | None = None,
    ):
        self.settings = settings
        self.catalog = catalog
        self.limiter = HostRateLimiter(settings.http.rate_limit_per_host)
        self.client = client or httpx.Client(
            headers={"User-Agent": settings.http.user_agent},
            timeout=settings.http.timeout,
            follow_redirects=True,
        )
        self.robots = RobotsChecker(settings.http.user_agent, client=self.client)

    def get(self, url: str, *, respect_robots: bool = True) -> httpx.Response:
        if respect_robots and not self.robots.can_fetch(url):
            raise PermissionError(f"robots.txt 不允许抓取: {url}")

        host = urlparse(url).netloc
        last_error: Exception | None = None
        for attempt in range(1, self.settings.http.max_retries + 1):
            self.limiter.wait(host)
            try:
                response = self.client.get(url)
                response.raise_for_status()
                return response
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == self.settings.http.max_retries:
                    break
                delay = self.settings.http.backoff_base**attempt
                logger.warning("请求失败(%s/%s)，%.1fs 后重试: %s", attempt, self.settings.http.max_retries, delay, url)
                time.sleep(delay)
        raise RuntimeError(f"抓取失败: {url}") from last_error

    def download(self, source_id: str, url: str, *, filename: str | None = None) -> DownloadResult:
        response = self.get(url)
        content = response.content
        sha256 = hashlib.sha256(content).hexdigest()

        suffix = Path(filename or urlparse(url).path).suffix or ".bin"
        path = (
            self.settings.snapshot_dir
            / source_id
            / date.today().isoformat()
            / f"{sha256[:16]}{suffix}"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(content)

        info = SnapshotInfo(
            source_id=source_id,
            url=url,
            path=str(path.relative_to(self.settings.data_dir)),
            sha256=sha256,
            content_type=response.headers.get("content-type", ""),
            size=len(content),
        )
        snapshot_id = self.catalog.add_snapshot(info) if self.catalog else None
        return DownloadResult(path=path, info=info, content=content, snapshot_id=snapshot_id)

    def close(self) -> None:
        self.client.close()
