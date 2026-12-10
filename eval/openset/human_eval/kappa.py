#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""计算两名评分者对开放题的 Cohen's Kappa。

用法：
    python eval/openset/human_eval/kappa.py
    python eval/openset/human_eval/kappa.py --a rater_A.csv --b rater_B.csv
    python eval/openset/human_eval/kappa.py --a rater_A.xlsx --b rater_B.xlsx

评分表需包含 id、score 两列（也兼容“编号”“评分”），score 取值 0/1/2。
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

CATS = [0, 1, 2]
BASE = Path(__file__).resolve().parent


def read_table(path: Path) -> list[dict]:
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        wb = load_workbook(path, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(item).strip() if item is not None else "" for item in rows[0]]
        out = []
        for row in rows[1:]:
            if not any(value is not None and str(value).strip() for value in row):
                continue
            out.append(dict(zip(headers, row)))
        return out
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def pick(row: dict, names: tuple[str, ...]) -> str:
    for name in names:
        if name in row and row[name] is not None:
            return str(row[name]).strip()
    return ""


def load_scores(path: Path) -> tuple[dict[str, int], dict[str, dict]]:
    scores: dict[str, int] = {}
    meta: dict[str, dict] = {}
    for lineno, row in enumerate(read_table(path), start=2):
        rid = pick(row, ("id", "编号", "ID"))
        if not rid:
            raise ValueError(f"{path} 第 {lineno} 行缺少 id")
        raw = pick(row, ("score", "评分", "评分(0/1/2)", "评分（0/1/2）"))
        if raw == "":
            raise ValueError(f"{path} 的 {rid} 还没有评分")
        try:
            value = int(float(raw))
        except ValueError as exc:
            raise ValueError(f"{path} 的 {rid} 评分不是数字：{raw!r}") from exc
        if value not in CATS:
            raise ValueError(f"{path} 的 {rid} 评分必须是 0/1/2，当前为 {value}")
        if rid in scores:
            raise ValueError(f"{path} 中 id 重复：{rid}")
        scores[rid] = value
        meta[rid] = {
            "type": pick(row, ("type", "题型")) or "unknown",
            "question": pick(row, ("question", "问题")),
        }
    return scores, meta


def gwet_ac1(a: list[int], b: list[int]) -> float | None:
    """Gwet's AC1，在评分高度集中时比 Cohen's κ 更稳定。"""
    n = len(a)
    if n == 0:
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    counts = Counter(a) + Counter(b)
    q = len(CATS)
    pi = {c: counts[c] / (2 * n) for c in CATS}
    expected = sum(pi[c] * (1 - pi[c]) for c in CATS) / (q - 1) if q > 1 else 0
    if expected >= 1:
        return None
    return round((observed - expected) / (1 - expected), 4)


def kappa_stats(a: list[int], b: list[int]) -> dict:
    n = len(a)
    if n == 0:
        return {
            "n": 0, "observed_agreement": 0, "expected_agreement": 0,
            "cohen_kappa": None, "gwet_ac1": None,
        }
    observed = sum(x == y for x, y in zip(a, b)) / n
    count_a = Counter(a)
    count_b = Counter(b)
    expected = sum((count_a[c] / n) * (count_b[c] / n) for c in CATS)
    value = (observed - expected) / (1 - expected) if expected < 1 else None
    return {
        "n": n,
        "observed_agreement": round(observed, 4),
        "expected_agreement": round(expected, 4),
        "cohen_kappa": round(value, 4) if value is not None else None,
        "gwet_ac1": gwet_ac1(a, b),
    }


def weighted_kappa(a: list[int], b: list[int], power: int) -> float | None:
    n = len(a)
    if n == 0:
        return None
    row = Counter(a)
    col = Counter(b)
    observed_weighted = 0.0
    expected_weighted = 0.0
    span = max(CATS) - min(CATS)
    for i in CATS:
        for j in CATS:
            weight = 1 - (abs(i - j) ** power) / (span ** power)
            observed_weighted += weight * sum(
                1 for x, y in zip(a, b) if x == i and y == j
            ) / n
            expected_weighted += weight * row[i] * col[j] / (n * n)
    if expected_weighted >= 1:
        return None
    return round(
        (observed_weighted - expected_weighted) / (1 - expected_weighted), 4
    )


def interpretation(value: float | None) -> str:
    if value is None:
        return "无法计算（评分完全一致或样本不足）"
    if value < 0:
        return "低于随机一致，需重评"
    if value < 0.20:
        return "轻微一致"
    if value < 0.40:
        return "一般，建议修改细则后重评"
    if value < 0.60:
        return "中等，勉强可用"
    if value < 0.80:
        return "较好，可在论文中报告"
    return "很好"


def main() -> None:
    parser = argparse.ArgumentParser(description="计算开放题双人评分 Kappa")
    parser.add_argument("--a", type=Path, default=BASE / "rater_A.csv", help="评分者 A 的表格")
    parser.add_argument("--b", type=Path, default=BASE / "rater_B.csv", help="评分者 B 的表格")
    parser.add_argument("--out", type=Path, default=BASE / "kappa_report.json", help="输出 JSON")
    args = parser.parse_args()

    scores_a, meta_a = load_scores(args.a)
    scores_b, _ = load_scores(args.b)
    if set(scores_a) != set(scores_b):
        only_a = sorted(set(scores_a) - set(scores_b))
        only_b = sorted(set(scores_b) - set(scores_a))
        raise SystemExit(f"两份表的 id 不一致：仅 A 有 {only_a}；仅 B 有 {only_b}")

    ids = sorted(scores_a)
    a = [scores_a[i] for i in ids]
    b = [scores_b[i] for i in ids]
    stats = kappa_stats(a, b)
    confusion = Counter((x, y) for x, y in zip(a, b))

    by_type: dict[str, dict] = {}
    groups: dict[str, list[str]] = defaultdict(list)
    for rid in ids:
        groups[meta_a[rid]["type"]].append(rid)
    for name, group_ids in sorted(groups.items()):
        ga = [scores_a[i] for i in group_ids]
        gb = [scores_b[i] for i in group_ids]
        item = kappa_stats(ga, gb)
        item["linear_weighted_kappa"] = weighted_kappa(ga, gb, 1)
        item["quadratic_weighted_kappa"] = weighted_kappa(ga, gb, 2)
        by_type[name] = item

    disagreements = [
        {
            "id": rid,
            "type": meta_a[rid]["type"],
            "question": meta_a[rid]["question"],
            "rater_a": scores_a[rid],
            "rater_b": scores_b[rid],
        }
        for rid in ids
        if scores_a[rid] != scores_b[rid]
    ]

    report = {
        **stats,
        "linear_weighted_kappa": weighted_kappa(a, b, 1),
        "quadratic_weighted_kappa": weighted_kappa(a, b, 2),
        "interpretation": interpretation(stats["cohen_kappa"]),
        "confusion": {f"{i}->{j}": confusion.get((i, j), 0) for i in CATS for j in CATS},
        "by_type": by_type,
        "disagreements": disagreements,
        "rater_a": str(args.a),
        "rater_b": str(args.b),
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"样本数：{report['n']}")
    print(f"实际一致率：{report['observed_agreement']:.2%}")
    print(f"期望一致率：{report['expected_agreement']:.2%}")
    print(f"Cohen's κ：{report['cohen_kappa']}（{report['interpretation']}）")
    print(f"Gwet's AC1：{report['gwet_ac1']}")
    print(f"线性加权 κ：{report['linear_weighted_kappa']}")
    print(f"二次加权 κ：{report['quadratic_weighted_kappa']}")
    print(f"分歧题：{len(disagreements)} 道")
    for item in disagreements:
        print(f"  {item['id']} [{item['type']}] A={item['rater_a']} B={item['rater_b']}")
    print(f"报告已写入：{args.out}")


if __name__ == "__main__":
    main()
