from .region import (
    MUNICIPALITIES,
    PROVINCES,
    RegionInfo,
    parse_region_list,
    parse_region_piece,
    repair_name_region,
    split_region,
)
from .text import html_to_text, normalize_name, normalize_width, parse_batch, stable_key

__all__ = [
    "MUNICIPALITIES",
    "PROVINCES",
    "RegionInfo",
    "html_to_text",
    "normalize_name",
    "normalize_width",
    "parse_batch",
    "parse_region_list",
    "parse_region_piece",
    "repair_name_region",
    "split_region",
    "stable_key",
]
