"""从阿里云 DataV.GeoAtlas 公开行政区划边界构建坐标缓存。

数据为公开的行政区划几何中心点（非项目点位），写入 ``config/geo_centroids.json``，
供清洗层为项目/子项补充近似经纬度，避免运行时依赖网络。
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "config" / "geo_centroids.json"
BASE = "https://geo.datav.aliyun.com/areas_v3/bound/{adcode}_full.json"
UA = "ICH-KG-RAG/0.1 (research; public data)"

PROVINCES = {
    110000: "北京市", 120000: "天津市", 130000: "河北省", 140000: "山西省",
    150000: "内蒙古自治区", 210000: "辽宁省", 220000: "吉林省", 230000: "黑龙江省",
    310000: "上海市", 320000: "江苏省", 330000: "浙江省", 340000: "安徽省",
    350000: "福建省", 360000: "江西省", 370000: "山东省", 410000: "河南省",
    420000: "湖北省", 430000: "湖南省", 440000: "广东省", 450000: "广西壮族自治区",
    460000: "海南省", 500000: "重庆市", 510000: "四川省", 520000: "贵州省",
    530000: "云南省", 540000: "西藏自治区", 610000: "陕西省", 620000: "甘肃省",
    630000: "青海省", 640000: "宁夏回族自治区", 650000: "新疆维吾尔自治区",
    710000: "台湾省", 810000: "香港特别行政区", 820000: "澳门特别行政区",
}

# 蜀道沿线及邻近、需要县区级精度的城市
CITY_ADCODES = [
    510100, 510600, 510700, 510800, 510900, 511300,
    511600, 511700, 511900, 610100, 610300, 610700, 610900, 621200,
]


def fetch(adcode: int) -> dict:
    url = BASE.format(adcode=adcode)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def centre(feature: dict) -> list[float] | None:
    props = feature.get("properties") or {}
    point = props.get("center") or props.get("centroid")
    if isinstance(point, list) and len(point) == 2:
        return [round(float(point[0]), 6), round(float(point[1]), 6)]
    return None


def entry(feature: dict) -> dict:
    props = feature.get("properties") or {}
    return {"coordinate": centre(feature), "adcode": props.get("adcode")}


def main() -> None:
    provinces: dict[str, dict] = {}
    cities: dict[str, dict] = {}
    counties: dict[str, dict] = {}
    county_index: dict[str, dict] = {}
    city_meta: dict[int, tuple[str, str]] = {}

    # 全国文件给出省级中心点
    try:
        national = fetch(100000)
        for feature in national.get("features", []):
            props = feature.get("properties") or {}
            if str(props.get("level") or "") == "province" and centre(feature):
                provinces[str(props.get("name") or "").strip()] = entry(feature)
    except Exception as exc:  # noqa: BLE001
        print(f"skip national: {exc}")

    for adcode, name in PROVINCES.items():
        try:
            data = fetch(adcode)
        except Exception as exc:  # noqa: BLE001
            print(f"skip {name}: {exc}")
            continue
        municipalities = {"北京市", "天津市", "上海市", "重庆市"}
        for feature in data.get("features", []):
            if not centre(feature):
                continue
            props = feature.get("properties") or {}
            child = str(props.get("name") or "").strip()
            level = str(props.get("level") or "")
            if level == "province":
                provinces[name] = entry(feature)
            elif level == "city":
                cities[f"{name}|{child}"] = entry(feature)
                city_meta[int(props.get("adcode") or 0)] = (name, child)
            elif level == "district" and name in municipalities:
                counties[f"{name}|{name}|{child}"] = entry(feature)
                county_index[f"{name}|{child}"] = entry(feature)
        time.sleep(0.15)

    for adcode in CITY_ADCODES:
        province, city = city_meta.get(adcode, ("", ""))
        if not city:
            print(f"skip county list {adcode}: no city meta")
            continue
        try:
            data = fetch(adcode)
        except Exception as exc:  # noqa: BLE001
            print(f"skip county list {adcode}: {exc}")
            continue
        for feature in data.get("features", []):
            if not centre(feature):
                continue
            props = feature.get("properties") or {}
            county = str(props.get("name") or "").strip()
            if not county:
                continue
            counties[f"{province}|{city}|{county}"] = entry(feature)
            county_index[f"{province}|{county}"] = entry(feature)
        time.sleep(0.15)

    payload = {
        "source": "阿里云 DataV.GeoAtlas 行政区划边界（https://geo.datav.aliyun.com）",
        "note": "坐标为行政区几何中心点，仅用于项目所在区县的近似定位，非项目实际点位。",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provinces": provinces,
        "cities": cities,
        "counties": counties,
        "county_index": county_index,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"wrote {OUT} provinces={len(provinces)} cities={len(cities)} counties={len(counties)}"
    )


if __name__ == "__main__":
    main()
