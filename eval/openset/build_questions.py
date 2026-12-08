# -*- coding: utf-8 -*-
"""由图谱字段构造开放题评测集（多属性综合，不是单字段查询）。"""
import json, random
from collections import Counter, defaultdict
from pathlib import Path

from ichkg.rag.index import GraphIndex

OUT = Path("eval/openset")
OUT.mkdir(parents=True, exist_ok=True)
random.seed(42)
g = GraphIndex()

linked = []
for pid, row in g.projects.items():
    lines = g.project_lines(pid)
    if not lines:
        continue
    regions = [r.get("raw", "") for r in (row.get("regions") or []) if r.get("raw")]
    if not regions:
        continue
    linked.append({"pid": pid, "row": row, "lines": [l.get("name", "") for l in lines], "regions": regions})

by_line = defaultdict(list)
for item in linked:
    for line in item["lines"]:
        by_line[line].append(item)

questions = []


def add(qtype, question, reference, evidence):
    questions.append(
        {
            "id": f"o{len(questions)+1:03d}",
            "question": question,
            "reference": reference,
            "type": qtype,
            "evidence": evidence,
        }
    )


# 1) 项目画像：级别、类别、批次、地区、线路（15 题）
picked, seen = [], set()
for line, items in by_line.items():
    random.shuffle(items)
    for item in items:
        if item["row"].get("name") in seen:
            continue
        picked.append(item)
        seen.add(item["row"].get("name"))
        break
pool = [x for x in linked if x["row"].get("name") not in seen]
random.shuffle(pool)
while len(picked) < 15 and pool:
    picked.append(pool.pop())

for item in picked[:15]:
    row = item["row"]
    name = row.get("name", "")
    level = row.get("level", "")
    category = row.get("category", "")
    batch = row.get("batch", "")
    year = row.get("batch_year", "")
    regions = "、".join(item["regions"][:2])
    line = "、".join(item["lines"])
    people = [p.get("name", "") for p in g.inheritors_of(item["pid"])][:3]
    ref = f"《{name}》是{level}{category}项目，{batch}"
    if year:
        ref += f"（{year}年公布）"
    ref += f"，申报地区为{regions}，属于蜀道{line}。"
    if people:
        ref += f"相关代表性传承人包括{'、'.join(people)}。"
    add(
        "profile",
        f"请从级别、类别、批次、申报地区和蜀道线路五个方面介绍《{name}》。",
        ref,
        [item["pid"]],
    )

# 2) 线路统计（4 题）
for line, items in by_line.items():
    cats = Counter(x["row"].get("category", "") for x in items)
    top_cat, top_n = cats.most_common(1)[0]
    examples = [x["row"].get("name", "") for x in items if x["row"].get("category") == top_cat][:4]
    ref = f"{line}共关联{len(items)}个非遗项目，其中{top_cat}类最多，共{top_n}项，代表项目有{'、'.join(examples)}。"
    add(
        "line_stat",
        f"蜀道{line}沿线一共关联多少个非遗项目？数量最多的类别是什么？请列举 3 个代表项目。",
        ref,
        [x["pid"] for x in items[:10]],
    )

# 3) 线路 + 类别筛选（8 题）
for line, items in list(by_line.items()):
    cats = Counter(x["row"].get("category", "") for x in items)
    for cat, _ in cats.most_common(2):
        names = [x["row"].get("name", "") for x in items if x["row"].get("category") == cat][:5]
        if len(names) < 3:
            continue
        ref = f"{line}沿线的{cat}类项目包括：{'、'.join(names)}。"
        add(
            "line_category",
            f"请列举蜀道{line}沿线 3 至 5 个{cat}类非遗项目。",
            ref,
            [x["pid"] for x in items if x["row"].get("category") == cat][:5],
        )

# 4) 项目对比（5 题）
pairs = []
for i, a in enumerate(linked):
    for b in linked[i + 1:]:
        if set(a["lines"]) & set(b["lines"]) and a["row"].get("batch_year") != b["row"].get("batch_year"):
            pairs.append((a, b))
        if len(pairs) >= 40:
            break
    if len(pairs) >= 40:
        break
random.shuffle(pairs)
for a, b in pairs[:5]:
    ra, rb = a["row"], b["row"]
    ref = (
        f"《{ra.get('name')}》为{ra.get('batch')}（{ra.get('batch_year')}年），"
        f"申报地区为{a['regions'][0]}；《{rb.get('name')}》为{rb.get('batch')}"
        f"（{rb.get('batch_year')}年），申报地区为{b['regions'][0]}。"
    )
    add(
        "comparison",
        f"比较《{ra.get('name')}》和《{rb.get('name')}》的公布批次、年份与申报地区。",
        ref,
        [a["pid"], b["pid"]],
    )

# 5) 区域聚合（4 题）
for line, items in by_line.items():
    regions = Counter(x["regions"][0] for x in items)
    top = regions.most_common(3)
    ref = f"{line}沿线项目主要分布在" + "、".join(f"{r}（{n}项）" for r, n in top) + "。"
    add(
        "region",
        f"蜀道{line}沿线的非遗项目主要分布在哪些地区？请按数量从多到少说明。",
        ref,
        [x["pid"] for x in items[:10]],
    )

with (OUT / "questions.jsonl").open("w", encoding="utf-8") as fh:
    for q in questions:
        fh.write(json.dumps(q, ensure_ascii=False) + "\n")

print("total", len(questions), Counter(q["type"] for q in questions))
for q in questions[:4]:
    print("\nQ:", q["question"])
    print("R:", q["reference"][:180])
