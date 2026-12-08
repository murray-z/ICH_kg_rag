"""robots.txt 检查。"""

from __future__ import annotations

import logging
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)


class RobotsChecker:
    def __init__(self, user_agent: str, client: httpx.Client | None = None):
        self.user_agent = user_agent
        self._client = client or httpx.Client(timeout=10.0, follow_redirects=True)
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def _parser(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._cache:
            return self._cache[origin]

        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(urljoin(origin, "/robots.txt"))
        try:
            response = self._client.get(parser.url)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                parser = None
        except httpx.HTTPError as exc:
            logger.warning("读取 robots.txt 失败，按允许处理: %s (%s)", origin, exc)
            parser = None

        self._cache[origin] = parser
        return parser

    def can_fetch(self, url: str) -> bool:
        parser = self._parser(url)
        if parser is None:
            return True
        return parser.can_fetch(self.user_agent, url)
