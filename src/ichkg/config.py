"""配置加载与路径解析。"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"


class HttpSettings(BaseModel):
    user_agent: str = "ICH-KG-RAG/0.1"
    timeout: float = 30.0
    rate_limit_per_host: float = 1.0
    max_retries: int = 3
    backoff_base: float = 1.5


class Settings(BaseModel):
    data_dir: Path = Path("data")
    log_level: str = "INFO"
    http: HttpSettings = Field(default_factory=HttpSettings)

    def model_post_init(self, __context: object) -> None:
        if not self.data_dir.is_absolute():
            self.data_dir = ROOT / self.data_dir

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def interim_dir(self) -> Path:
        return self.data_dir / "interim"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def snapshot_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def catalog_db(self) -> Path:
        return self.data_dir / "catalog.db"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.raw_dir,
            self.interim_dir,
            self.processed_dir,
            self.snapshot_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


class SourceSpec(BaseModel):
    id: str
    name: str
    url: str = ""
    kind: str
    enabled: bool = False
    priority: int = 9
    license: str = ""
    notes: str = ""


def load_settings(path: Path | None = None) -> Settings:
    path = path or CONFIG_DIR / "settings.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    settings = Settings(**data)
    settings.ensure_dirs()
    return settings


def load_sources(path: Path | None = None) -> list[SourceSpec]:
    path = path or CONFIG_DIR / "sources.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [SourceSpec(**item) for item in data.get("sources", [])]


def get_source(source_id: str) -> SourceSpec:
    for spec in load_sources():
        if spec.id == source_id:
            return spec
    raise KeyError(f"未登记的数据源: {source_id}")
