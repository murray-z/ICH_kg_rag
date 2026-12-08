"""清洗层输出的实体与对齐记录模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectEntity(BaseModel):
    """主项目：同一项目编号（国家级）或同一名称（省/市级）聚合后的实体。"""

    entity_id: str
    name: str
    name_norm: str
    category: str = ""
    category_raw: str = ""
    level: str = ""
    code: str = ""
    batch: str = ""
    batch_year: str = ""
    item_count: int = 0
    protection_units: list[str] = Field(default_factory=list)
    regions: list[dict] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    # 来源可信度：official=官方名录，secondary=二手转录，mixed=两者合并
    source_quality: str = ""
    confidence: str = ""
    verify: bool = False
    evidence: list[str] = Field(default_factory=list)
    # 行政区中心点近似坐标（county/city/province 表示精度）
    latitude: float | None = None
    longitude: float | None = None
    coord_level: str = ""
    coord_source: str = ""
    shudao_lines: list[str] = Field(default_factory=list)
    # 线路判定粒度：county=区县精确，name_county=名称含区县，name=名称关键词，city=市域主线路
    shudao_scope: str = ""
    # 层级归属：national=国家级，upper_linked=已对齐上级，local_only=地方独有
    hierarchy_status: str = ""


class ProjectItemEntity(BaseModel):
    """子项：名录中的一条申报地区/单位记录。"""

    entity_id: str
    project_id: str
    name: str
    name_norm: str
    category: str = ""
    category_raw: str = ""
    batch: str = ""
    batch_year: str = ""
    level: str = ""
    source_id: str = ""
    source_key: str = ""
    code: str = ""
    region_raw: str = ""
    province: str = ""
    city: str = ""
    county: str = ""
    town: str = ""
    protection_unit: str = ""
    all_regions: list[dict] = Field(default_factory=list)
    protection_units: list[str] = Field(default_factory=list)
    project_type: str = ""
    content: str = ""
    # 正文来源：ihchina_national=复用同项目国家级正文，其余为公开补充源标识
    content_source: str = ""
    content_url: str = ""
    content_confidence: str = ""
    # 补充层溯源字段：二手来源逐条保留，不与官方主层混同
    source_url: str = ""
    source_quality: str = ""
    confidence: str = ""
    verify: bool = False
    evidence: str = ""
    verify_note: str = ""
    # 补充层核验状态：official/count_verified/source_corroborated/not_public/unverified
    verification_status: str = ""
    verification_method: str = ""
    verification_url: str = ""
    latitude: float | None = None
    longitude: float | None = None
    coord_level: str = ""
    coord_source: str = ""
    shudao_lines: list[str] = Field(default_factory=list)
    shudao_scope: str = ""
    # 县区字段来源：protection_unit=由保护单位名回填，canonical_name=历史县名归一
    region_source: str = ""
    region_note: str = ""


class InheritorEntity(BaseModel):
    """传承人：以姓名 + 项目 + 地区消除同名歧义。"""

    entity_id: str
    name: str
    name_norm: str
    project_id: str = ""
    project_name: str = ""
    category: str = ""
    category_raw: str = ""
    batch: str = ""
    batch_year: str = ""
    gender: str = ""
    ethnicity: str = ""
    region_raw: str = ""
    province: str = ""
    city: str = ""
    county: str = ""
    level: str = ""
    source_id: str = ""
    source_key: str = ""
    latitude: float | None = None
    longitude: float | None = None
    coord_level: str = ""
    coord_source: str = ""
    # 地区来源：ihchina=官方字段，project_backfill=由关联项目回填，missing=缺失
    region_source: str = ""
    region_confidence: str = ""


class LineNode(BaseModel):
    """蜀道线路上的空间节点：关隘、驿铺、栈道段、古柏群、渡口。"""

    entity_id: str
    name: str
    node_type: str
    line: str
    admin: str = ""
    province: str = ""
    city: str = ""
    county: str = ""
    seq: int = 0
    latitude: float | None = None
    longitude: float | None = None
    coord_source: str = ""
    source_url: str = ""
    evidence: str = ""
    confidence: str = "medium"


class LineSegment(BaseModel):
    """同一线路上相邻节点构成的线路段，用于表达线路连续性。"""

    entity_id: str
    line: str
    from_node: str
    to_node: str
    seq: int
    length_km: float | None = None
    source: str = "derived_node_sequence"


class ProjectNodeLink(BaseModel):
    """“项目—节点—线路”关联：项目申报地区与节点同属一个空间范围。"""

    entity_id: str
    project_item: str
    node: str
    line: str
    relation: str = "same_area"
    match_level: str = ""
    distance_km: float | None = None
    confidence: str = "medium"
    evidence: str = ""


class Alignment(BaseModel):
    """跨源/跨层级实体对齐记录。"""

    from_entity: str
    to_entity: str
    relation: str = "same_as"
    level: str = "exact"
    confidence: float = 1.0
    evidence: str = ""
