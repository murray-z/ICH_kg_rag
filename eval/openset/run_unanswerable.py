# -*- coding: utf-8 -*-
"""不可答问题：比较完整流程、去自检与纯大模型的拒答行为。"""
import json
from pathlib import Path

from ichkg.rag.pipeline import RagPipeline

Q = Path("eval/openset/unanswerable.jsonl")
OUT = Path("eval/openset")
questions = [json.loads(line) for line in Q.read_text(encoding="utf-8").splitlines() if line.strip()]
methods = {"full": "full", "no_selfcheck": "no_selfcheck", "pure_llm": "pure_llm"}

rows = []
for name, mode in methods.items():
    print("method", name, flush=True)
    pipeline = RagPipeline(use_llm=True, mode=mode)
    for q in questions:
        ans = pipeline.answer(q["question"])
        rows.append(
            {
                "method": name,
                "id": q["id"],
                "type": q["type"],
                "question": q["question"],
                "answer": ans.answer,
                "refused": ans.refused,
                "citation_count": len(ans.citations),
                "latency_ms": ans.latency_ms,
                "correct_behavior": ans.refused,
            }
        )
        print(f"  {q['id']} refused={ans.refused} cited={len(ans.citations)}", flush=True)

summary = {}
for name in methods:
    sub = [r for r in rows if r["method"] == name]
    summary[name] = {
        "total": len(sub),
        "refused": sum(r["refused"] for r in sub),
        "refusal_rate": round(sum(r["refused"] for r in sub) / len(sub), 4),
        "answered": sum(not r["refused"] for r in sub),
        "answered_rate": round(sum(not r["refused"] for r in sub) / len(sub), 4),
        "by_type": {},
    }
    for t in sorted({r["type"] for r in sub}):
        part = [r for r in sub if r["type"] == t]
        summary[name]["by_type"][t] = {
            "n": len(part),
            "refusal_rate": round(sum(r["refused"] for r in part) / len(part), 4),
        }

with (OUT / "unanswerable_results.jsonl").open("w", encoding="utf-8") as fh:
    for row in rows:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
(OUT / "unanswerable_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
