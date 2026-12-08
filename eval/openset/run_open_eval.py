# -*- coding: utf-8 -*-
"""开放题对比评测：完整 KG-RAG、BM25-only、纯大模型。"""
import json, statistics, time
from pathlib import Path

from ichkg.rag.pipeline import RagPipeline
from ichkg.rag.llm import DashScopeLLM

Q = Path("eval/openset/questions.jsonl")
OUT = Path("eval/openset")
questions = [json.loads(line) for line in Q.read_text(encoding="utf-8").splitlines() if line.strip()]
judge = DashScopeLLM.from_env()
print("llm available", judge.available, "questions", len(questions), flush=True)

METHODS = {
    "full": {"mode": "full"},
    "bm25_only": {"mode": "bm25_only"},
    "pure_llm": {"mode": "pure_llm"},
}

JUDGE_SYSTEM = "你是非物质文化遗产领域的评测专家，只输出 JSON，不要输出其他内容。"


def judge_answer(question: str, reference: str, answer: str) -> tuple[int, str]:
    user = (
        f"问题：{question}\n\n"
        f"参考答案：{reference}\n\n"
        f"待评答案：{answer}\n\n"
        "评分标准：2=关键事实全部正确；1=部分正确但有遗漏或表述不完整；"
        "0=关键事实错误、答非所问或拒答。\n"
        '只输出 JSON：{"score": 2, "reason": "简要理由"}'
    )
    try:
        data = judge.chat_json(
            [
                {"role": "system", "content": JUDGE_SYSTEM},
                {"role": "user", "content": user},
            ],
            temperature=0.0,
            max_tokens=200,
        )
        score = int(data.get("score", 0))
        return max(0, min(2, score)), str(data.get("reason", ""))[:200]
    except Exception as exc:
        return 0, f"judge_error: {exc}"


all_rows = []
for method, kwargs in METHODS.items():
    print("method", method, flush=True)
    pipeline = RagPipeline(use_llm=True, **kwargs)
    for i, q in enumerate(questions, start=1):
        started = time.perf_counter()
        ans = pipeline.answer(q["question"])
        score, reason = judge_answer(q["question"], q["reference"], ans.answer)
        all_rows.append(
            {
                "method": method,
                "id": q["id"],
                "type": q["type"],
                "question": q["question"],
                "reference": q["reference"],
                "answer": ans.answer,
                "score": score,
                "reason": reason,
                "citation_count": len(ans.citations),
                "refused": ans.refused,
                "generator": ans.generator,
                "latency_ms": ans.latency_ms,
                "wall_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        print(f"  {i}/{len(questions)} score={score} cited={len(ans.citations)} "
              f"refused={ans.refused}", flush=True)

summary = {}
for method in METHODS:
    rows = [r for r in all_rows if r["method"] == method]
    scores = [r["score"] for r in rows]
    summary[method] = {
        "total": len(rows),
        "avg_score": round(sum(scores) / len(scores), 4) if scores else 0,
        "score2_rate": round(sum(s == 2 for s in scores) / len(scores), 4) if scores else 0,
        "score1_rate": round(sum(s == 1 for s in scores) / len(scores), 4) if scores else 0,
        "score0_rate": round(sum(s == 0 for s in scores) / len(scores), 4) if scores else 0,
        "citation_rate": round(sum(r["citation_count"] > 0 for r in rows) / len(rows), 4) if rows else 0,
        "refused_rate": round(sum(r["refused"] for r in rows) / len(rows), 4) if rows else 0,
        "avg_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows), 2) if rows else 0,
        "by_type": {},
    }
    for t in sorted({r["type"] for r in rows}):
        sub = [r["score"] for r in rows if r["type"] == t]
        summary[method]["by_type"][t] = {
            "n": len(sub),
            "avg_score": round(sum(sub) / len(sub), 4) if sub else 0,
        }

with (OUT / "results.jsonl").open("w", encoding="utf-8") as fh:
    for row in all_rows:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
