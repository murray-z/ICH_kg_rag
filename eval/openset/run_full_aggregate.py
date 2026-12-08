# -*- coding: utf-8 -*-
"""开放题复评：仅完整流程（加入线路聚合后）。"""
import json, statistics
from pathlib import Path
from ichkg.rag.pipeline import RagPipeline
from ichkg.rag.llm import DashScopeLLM

qs = [json.loads(l) for l in Path("eval/openset/questions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
judge = DashScopeLLM.from_env()
pipeline = RagPipeline(use_llm=True)
rows = []
for i, q in enumerate(qs, 1):
    ans = pipeline.answer(q["question"])
    user = (
        f"问题：{q['question']}\n\n参考答案：{q['reference']}\n\n待评答案：{ans.answer}\n\n"
        "评分标准：2=关键事实全部正确；1=部分正确但有遗漏；0=错误、答非所问或拒答。"
        '只输出 JSON：{"score": 2, "reason": "简要理由"}'
    )
    try:
        data = judge.chat_json(
            [{"role": "system", "content": "你是非物质文化遗产领域的评测专家，只输出 JSON。"},
             {"role": "user", "content": user}],
            temperature=0.0, max_tokens=200,
        )
        score = max(0, min(2, int(data.get("score", 0))))
        reason = str(data.get("reason", ""))[:200]
    except Exception as exc:
        score, reason = 0, f"judge_error: {exc}"
    rows.append({"id": q["id"], "type": q["type"], "question": q["question"],
                 "reference": q["reference"], "answer": ans.answer, "score": score,
                 "reason": reason, "citation_count": len(ans.citations),
                 "refused": ans.refused, "latency_ms": ans.latency_ms})
    print(f"{i}/{len(qs)} score={score} cited={len(ans.citations)} refused={ans.refused}", flush=True)

summary = {"total": len(rows), "avg_score": round(statistics.mean(r["score"] for r in rows), 4),
           "score2_rate": round(sum(r["score"] == 2 for r in rows) / len(rows), 4),
           "score1_rate": round(sum(r["score"] == 1 for r in rows) / len(rows), 4),
           "score0_rate": round(sum(r["score"] == 0 for r in rows) / len(rows), 4),
           "citation_rate": round(sum(r["citation_count"] > 0 for r in rows) / len(rows), 4),
           "refused_rate": round(sum(r["refused"] for r in rows) / len(rows), 4),
           "avg_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows), 2),
           "by_type": {}}
for t in sorted({r["type"] for r in rows}):
    sub = [r for r in rows if r["type"] == t]
    summary["by_type"][t] = {"n": len(sub), "avg_score": round(statistics.mean(r["score"] for r in sub), 4)}
with open("eval/openset/results_full_v2.jsonl", "w", encoding="utf-8") as fh:
    for r in rows: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
Path("eval/openset/summary_full_v2.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
