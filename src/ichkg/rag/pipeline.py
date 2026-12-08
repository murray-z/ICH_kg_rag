"""RAG 流水线：查询理解 → 双路召回 → RRF 融合 → 证据约束生成 → 自检。

实现遵循规划第 5 节，但生成阶段使用可复现的模板化作答：结构化问题由图谱
事实直接回答，开放问题由文本证据片段作答；所有答案必须带回证据实体与引用，
无证据时拒答。这样可在离线条件下跑通评测，并为后续接入大模型保留接口。
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ROOT, Settings, load_settings
from .index import (
    PROJECT_TYPES,
    BM25Index,
    Chunk,
    GraphIndex,
    build_text_index,
    normalize_name,
    tokenize,
)
from .llm import DashScopeLLM, Generation, LLMError, QueryPlan

OUT_DIR = ROOT / "eval" / "rag"
QUESTIONS_PATH = ROOT / "eval" / "questions" / "questions.jsonl"

RRF_K = 60
MIN_TEXT_SCORE = 1.0
CATEGORIES = (
    "民间文学", "传统音乐", "传统舞蹈", "传统戏剧", "曲艺",
    "传统体育、游艺与杂技", "传统美术", "传统技艺", "传统医药", "民俗",
)

# 开放问题相关性校验时忽略的通用词，避免仅凭“项目/文化/上的”等词拼凑答案。
STOP_TERMS = {
    "哪些", "什么", "哪一", "一个", "属于", "共有", "多少", "项目", "文化", "遗产",
    "非物质", "物质", "代表", "代表性", "相关", "公布", "年份", "申报", "地区", "单位",
    "国家级", "省级", "市级", "非遗", "有哪", "上的", "的是", "是什", "么是", "怎么",
    "如何", "介绍", "一下", "情况", "主要", "特点", "有什", "哪个", "哪里", "请问",
    "的话", "以及", "还有", "是否", "可以", "需要",
}


@dataclass
class Evidence:
    text: str
    source: str
    kind: str
    score: float = 0.0
    doc_id: str = ""
    para_id: str = ""


@dataclass
class Citation:
    label: str
    entity_id: str
    entity_type: str
    name: str
    source_file: str = ""
    source_field: str = ""
    source_url: str = ""
    evidence: str = ""
    kind: str = "graph"


@dataclass
class Answer:
    question: str
    answer: str
    citations: list[Citation] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    refused: bool = False
    verified: bool = False
    question_type: str = "open"
    confidence: float = 0.0
    latency_ms: float = 0.0
    generator: str = "template"
    explanation: str = ""

    @property
    def evidence_entities(self) -> list[str]:
        seen: dict[str, None] = {}
        for citation in self.citations:
            seen.setdefault(citation.entity_id, None)
        return list(seen)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "answer": self.answer,
            "explanation": self.explanation,
            "question_type": self.question_type,
            "generator": self.generator,
            "refused": self.refused,
            "verified": self.verified,
            "confidence": self.confidence,
            "latency_ms": self.latency_ms,
            "evidence_entities": self.evidence_entities,
            "citations": [
                {
                    "label": citation.label,
                    "entity_id": citation.entity_id,
                    "entity_type": citation.entity_type,
                    "name": citation.name,
                    "source_file": citation.source_file,
                    "source_field": citation.source_field,
                    "source_url": citation.source_url,
                    "evidence": citation.evidence,
                    "kind": citation.kind,
                }
                for citation in self.citations
            ],
            "evidence": [
                {
                    "text": item.text,
                    "source": item.source,
                    "kind": item.kind,
                    "score": item.score,
                    "doc_id": item.doc_id,
                    "para_id": item.para_id,
                }
                for item in self.evidence
            ],
        }


@dataclass
class Query:
    text: str
    kind: str
    slots: dict[str, str] = field(default_factory=dict)


@dataclass
class Fact:
    answer: str
    citations: list[Citation]


@dataclass
class _Pattern:
    kind: str
    regex: re.Pattern[str]


PATTERNS = [
    _Pattern("comparison_year", re.compile(r"《(?P<a>[^》]+)》和《(?P<b>[^》]+)》哪一个公布年份更早")),
    _Pattern("cross_level", re.compile(r"省级非遗项目《(?P<name>[^》]+)》对应哪个国家级项目")),
    _Pattern("project_category", re.compile(r"《(?P<name>[^》]+)》属于哪一类非物质文化遗产")),
    _Pattern("project_batch", re.compile(r"《(?P<name>[^》]+)》是第几批")),
    _Pattern("project_year", re.compile(r"《(?P<name>[^》]+)》是哪一年公布")),
    _Pattern("project_region", re.compile(r"《(?P<name>[^》]+)》的申报地区或单位")),
    _Pattern("project_inheritors", re.compile(r"哪些国家级代表性传承人与《(?P<name>[^》]+)》相关")),
    _Pattern("shudao_line", re.compile(r"非遗项目《(?P<name>[^》]+)》属于蜀道哪条线路")),
    _Pattern(
        "inheritor_project",
        re.compile(r"传承人(?P<name>.+?)(?:[（(](?P<region>[^（）()]+)[）)])?的代表性项目"),
    ),
    _Pattern("region_count", re.compile(r"(?P<region>.+?)共有多少项国家级非物质文化遗产代表性项目")),
]


def understand(question: str) -> Query:
    text = question.strip()
    for pattern in PATTERNS:
        match = pattern.regex.search(text)
        if match:
            return Query(text=text, kind=pattern.kind, slots=match.groupdict())
    return Query(text=text, kind="open", slots={})


class RagPipeline:
    """双路检索与证据约束问答，可选接入百炼大模型。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        graph: GraphIndex | None = None,
        text_index: BM25Index | None = None,
        llm: DashScopeLLM | None = None,
        use_llm: bool | None = None,
        mode: str = "full",
    ) -> None:
        if mode not in {
            "full", "kg_only", "bm25_only", "no_linked",
            "no_selfcheck", "no_numeric", "pure_llm",
        }:
            raise ValueError(f"未知评测模式：{mode}")
        settings = settings or load_settings()
        self.settings = settings
        self.mode = mode
        self.graph = graph or GraphIndex(settings)
        self.text_index = text_index if text_index is not None else build_text_index(settings)
        if llm is None and use_llm:
            llm = DashScopeLLM.from_env()
        if use_llm is None:
            use_llm = bool(llm is not None and llm.available)
        self.llm = llm
        self.use_llm = bool(use_llm and llm is not None and llm.available)
        # 线路到项目的反向索引，供线路统计、类别列举和区域分布查询使用。
        self._line_projects: dict[str, list[str]] = {}
        for project_id in self.graph.projects:
            for line in self.graph.project_lines(project_id):
                self._line_projects.setdefault(line.get("node_id", ""), []).append(project_id)

    # ---- 对外接口 ---------------------------------------------------------

    def answer(self, question: str, *, use_llm: bool | None = None) -> Answer:
        started = time.perf_counter()
        if self.mode == "pure_llm":
            return self._answer_pure(question, started)
        llm_on = self.use_llm if use_llm is None else bool(
            use_llm and self.llm is not None and self.llm.available
        )
        query = understand(question)
        aggregate = self._aggregate_citations(question) if query.kind == "open" else []

        fact: Fact | None = None
        plan: QueryPlan | None = None
        generator = "template"
        explanation = ""

        if self.mode != "bm25_only" and query.kind != "open":
            fact = self._answer_fact(query)
        if fact is None and llm_on and not aggregate and self.mode != "bm25_only":
            plan = self._plan_with_llm(question)
            if plan is not None and plan.intent != "open":
                fact = self._fact_from_plan(plan)

        search_query = question
        if plan is not None and plan.intent != "open" and plan.rewritten_query:
            search_query = plan.rewritten_query
        text_hits = (
            [] if self.mode == "kg_only"
            else self.text_index.search(search_query, top_k=8)
        )

        if fact is not None:
            citations = self._dedupe(fact.citations)
            self._assign_labels(citations)
            answer_text = fact.answer
            question_type = plan.intent if plan is not None and plan.intent != "open" else query.kind
            confidence = 0.95
            if plan is not None:
                generator = "llm"
            if llm_on:
                explanation = self._explain_with_llm(question, citations)
                if explanation:
                    generator = "llm"
        elif self.mode != "bm25_only" and query.kind != "open" and not aggregate:
            # 结构化意图已识别但实体未链接：按“无证据拒答”处理。
            answer_text, citations = "", []
            question_type = plan.intent if plan is not None else query.kind
            confidence = 0.0
        else:
            if self.mode in {"bm25_only", "no_linked"}:
                linked = []
            else:
                linked = aggregate + (
                    self._linked_citations(question) if llm_on or not text_hits else []
                )
            answer_text, citations, generator = self._answer_open(
                question, text_hits, linked, llm_on
            )
            question_type = "open"
            confidence = 0.55 if answer_text else 0.0
            if generator == "llm":
                confidence = 0.7

        refused = not answer_text or not citations
        if refused:
            answer_text = "现有公开证据不足，无法回答该问题。"
            citations = []
            explanation = ""
            confidence = 0.0

        verified = (
            True if refused or self.mode == "no_selfcheck"
            else self._self_check(answer_text, citations, question_type)
        )
        if not verified:
            answer_text = "现有公开证据不足以支撑该答案，已拒绝作答。"
            citations = []
            explanation = ""
            refused = True
            confidence = 0.0

        fused = self._fuse(citations, text_hits)
        answer = Answer(
            question=question,
            answer=answer_text,
            citations=citations,
            evidence=fused,
            refused=refused,
            verified=verified,
            question_type=question_type,
            confidence=confidence,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            generator=generator,
            explanation=explanation,
        )
        self._label(answer)
        return answer

    def _answer_pure(self, question: str, started: float) -> Answer:
        """纯大模型基线：不使用图谱或文本检索，也不产出引用。"""
        text = ""
        if self.llm is not None and self.llm.available:
            try:
                text = self.llm.chat(
                    [
                        {
                            "role": "system",
                            "content": "你是非物质文化遗产领域的问答助手。"
                            "请直接、简洁地回答用户问题，不要输出引用标记。",
                        },
                        {"role": "user", "content": question},
                    ],
                    temperature=0.0,
                    max_tokens=300,
                ).strip()
            except LLMError:
                text = ""
        return Answer(
            question=question,
            answer=text or "大模型未返回有效答案。",
            citations=[],
            refused=not bool(text),
            verified=False,
            question_type=understand(question).kind,
            confidence=0.5 if text else 0.0,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            generator="llm" if text else "template",
        )

    # ---- 结构化问题 -------------------------------------------------------

    def _answer_fact(self, query: Query) -> Fact | None:
        slots = query.slots
        kind = query.kind
        if kind == "comparison_year":
            return self._comparison_year(slots["a"], slots["b"])
        if kind == "region_count":
            return self._region_count(slots["region"])
        if kind == "inheritor_project":
            return self._inheritor_project(slots["name"], slots.get("region", ""))
        if kind in {"project_category", "project_batch", "project_year", "project_region",
                    "project_inheritors", "shudao_line", "cross_level"}:
            return self._project_fact(kind, slots["name"])
        return None

    # ---- 大模型查询理解 ---------------------------------------------------

    def _plan_with_llm(self, question: str) -> QueryPlan | None:
        """名称召回候选实体后交由大模型做意图分类与实体链接。"""
        if not self.use_llm or self.llm is None:
            return None
        candidates: list[dict[str, str]] = []
        positions: dict[str, int] = {}
        for score, node in self.graph.search_entities(question, limit=10):
            if score < 0.9:
                break
            name = node.get("name", "")
            if not name:
                continue
            payload = {
                "name": name,
                "type": node.get("node_type", ""),
                "level": node.get("level", ""),
                "category": node.get("category", ""),
            }
            if name not in positions:
                positions[name] = len(candidates)
                candidates.append(payload)
            elif node.get("node_type") == "非遗项目":
                # 同名子项与项目并存时，优先把项目节点交给模型做实体链接。
                candidates[positions[name]] = payload
        return self.llm.plan_query(question, candidates)

    def _fact_from_plan(self, plan: QueryPlan) -> Fact | None:
        """把模型给出的意图与槽位映射到既有的确定性图谱查询。"""
        project = plan.project or (plan.entities[0] if plan.entities else "")
        structured = {
            "project_category",
            "project_batch",
            "project_year",
            "project_region",
            "project_inheritors",
            "shudao_line",
            "cross_level",
        }
        if plan.intent in structured:
            return self._project_fact(plan.intent, project) if project else None
        if plan.intent == "inheritor_project":
            return self._inheritor_project(plan.inheritor, plan.region) if plan.inheritor else None
        if plan.intent == "region_count":
            return self._region_count(plan.region) if plan.region else None
        if plan.intent == "comparison_year":
            names = [item for item in [plan.project, *plan.comparison, *plan.entities] if item]
            unique = list(dict.fromkeys(names))
            return self._comparison_year(unique[0], unique[1]) if len(unique) >= 2 else None
        return None

    def _project_fact(self, kind: str, name: str) -> Fact | None:
        level = ""
        if kind == "project_batch":
            level = "国家级"
        elif kind == "cross_level":
            level = "省级"
        node = self.graph.find_project(name, level)
        if node is None and level:
            node = self.graph.find_project(name)
        if node is None:
            return None
        node_id = node["node_id"]
        project = self.graph.projects.get(node_id) or self.graph.items.get(node_id) or {}

        if kind == "project_category":
            value = node.get("category") or project.get("category", "")
            if not value:
                return None
            citations = [self._node_citation(node, f"《{node['name']}》的类别为{value}", "category")]
            citations += self._relation_citations(node_id, "属于")
            return Fact(value, citations)

        if kind == "project_batch":
            value = node.get("batch") or project.get("batch", "")
            if not value:
                return None
            citations = [self._node_citation(node, f"《{node['name']}》的批次为{value}", "batch")]
            citations += self._relation_citations(node_id, "公布于")
            return Fact(value, citations)

        if kind == "project_year":
            value = node.get("batch_year") or project.get("batch_year", "")
            if not value:
                return None
            citations = [self._node_citation(node, f"《{node['name']}》的公布年份为{value}", "batch_year")]
            citations += self._relation_citations(node_id, "公布于")
            return Fact(value, citations)

        if kind == "project_region":
            values: set[str] = set()
            citations = [self._node_citation(node, f"《{node['name']}》的申报地区见关联子项", "region_raw")]
            for item in self.graph.project_items(node_id):
                row = self.graph.items.get(item["node_id"], {})
                value = row.get("region_raw") or row.get("protection_unit") or ""
                if not value:
                    continue
                values.add(value)
                citations.append(
                    self._node_citation(item, f"申报地区或单位：{value}", "region_raw")
                )
            if not values:
                return None
            return Fact("、".join(sorted(values)), citations)

        if kind == "project_inheritors":
            people = self.graph.inheritors_of(node_id)
            names = sorted({person.get("name", "") for person in people if person.get("name")})
            if not names:
                return None
            citations = [
                self._node_citation(node, f"《{node['name']}》的关联传承人：{'、'.join(names)}", "inheritor")
            ]
            citations += [
                self._node_citation(person, f"传承人{person['name']}传承《{node['name']}》", "name")
                for person in people
            ]
            return Fact("、".join(names), citations)

        if kind == "shudao_line":
            lines = self.graph.project_lines(node_id)
            if not lines:
                return None
            values = sorted({line.get("name", "") for line in lines if line.get("name")})
            if not values:
                return None
            citations = [self._node_citation(node, f"《{node['name']}》的线路归属为{'、'.join(values)}", "shudao_lines")]
            citations += [
                self._node_citation(line, f"属于蜀道{line['name']}", "shudao_lines")
                for line in lines
            ]
            return Fact("、".join(values), citations)

        if kind == "cross_level":
            if node.get("level") != "省级":
                return None
            for edge in self.graph.out(node_id, "同义于|候选同义"):
                target = self.graph.nodes.get(edge.to_id, {})
                if target.get("node_type") != "非遗项目" or target.get("level") != "国家级":
                    continue
                citations = [
                    self._node_citation(node, f"省级非遗项目《{node['name']}》", "entity_id"),
                    self._node_citation(
                        target,
                        edge.evidence or f"《{node['name']}》与《{target['name']}》为同一项目",
                        "name",
                        source_url=edge.source_url,
                    ),
                ]
                return Fact(target.get("name", ""), citations)
        return None

    def _comparison_year(self, first_name: str, second_name: str) -> Fact | None:
        first = self.graph.find_project(first_name)
        second = self.graph.find_project(second_name)
        if first is None or second is None:
            return None
        first_row = self.graph.projects.get(first["node_id"], {})
        second_row = self.graph.projects.get(second["node_id"], {})
        first_year = first.get("batch_year") or first_row.get("batch_year", "")
        second_year = second.get("batch_year") or second_row.get("batch_year", "")
        if not first_year.isdigit() or not second_year.isdigit():
            return None
        earlier = first if int(first_year) <= int(second_year) else second
        citations = [
            self._node_citation(
                item,
                f"《{item['name']}》公布于{item.get('batch_year', '')}年",
                "batch_year",
            )
            for item in (first, second)
        ]
        return Fact(earlier["name"], citations)

    def _inheritor_project(self, name: str, region: str) -> Fact | None:
        node = self.graph.find_inheritor(name, region)
        if node is None:
            return None
        row = self.graph.inheritors.get(node["node_id"], {})
        value = row.get("project_name", "")
        if not value:
            return None
        citations = [
            self._node_citation(
                node,
                f"传承人{node['name']}的代表性项目为《{value}》",
                "project_id",
            )
        ]
        for edge in self.graph.out(node["node_id"], "传承"):
            target = self.graph.nodes.get(edge.to_id, {})
            if target.get("node_type") == "非遗项目":
                citations.append(
                    self._node_citation(
                        target,
                        edge.evidence or f"传承人{node['name']}传承《{target['name']}》",
                        "project_id",
                        source_url=edge.source_url,
                    )
                )
                break
        return Fact(value, citations)

    def _region_count(self, region: str) -> Fact | None:
        region = normalize_name(region)
        split = region.find("省")
        if split < 0:
            return None
        province = region[: split + 1]
        city = region[split + 1 :]
        project_ids: set[str] = set()
        citations: list[Citation] = []
        for item in self.graph.nodes_of_type("子项"):
            if item.get("level") != "国家级":
                continue
            if item.get("province") != province:
                continue
            if city and item.get("city") != city:
                continue
            project_id = self.graph.item_project(item["node_id"])
            if project_id and project_id not in project_ids:
                project_ids.add(project_id)
                citations.append(
                    self._node_citation(
                        self.graph.nodes[project_id],
                        f"《{self.graph.nodes[project_id].get('name', '')}》为{region}国家级项目",
                        "level",
                    )
                )
        if not project_ids:
            return None
        return Fact(str(len(project_ids)), citations)

    # ---- 开放问题与图谱召回 -----------------------------------------------

    def _answer_open(
        self,
        question: str,
        hits: list[tuple[float, Chunk]],
        linked: list[Citation],
        llm_on: bool,
    ) -> tuple[str, list[Citation], str]:
        citations = self._build_context(question, hits, linked)
        if not citations:
            return "", [], "template"
        self._assign_labels(citations)

        if llm_on and self.llm is not None:
            generation = self.llm.generate_answer(question, self._evidence_pack(citations))
            if self._validate_generation(generation, citations):
                return generation.answer.strip(), citations, "llm"
            if generation is not None and not generation.sufficient:
                # 模型明确判断证据不足时直接拒答，避免用弱相关片段拼答案。
                return "", [], "template"

        text_citations = [item for item in citations if item.kind == "text"]
        if text_citations:
            parts = [f"{item.evidence} [{item.label}]" for item in text_citations[:2]]
            return "根据公开资料：" + "；".join(parts), citations, "template"

        graph_citations = [
            item
            for item in citations
            if self._relevant_text(question, f"{item.name} {item.evidence}")
        ][:2]
        if not graph_citations:
            return "", [], "template"
        parts = [f"{item.evidence} [{item.label}]" for item in graph_citations]
        return "根据知识图谱：" + "；".join(parts), citations, "template"

    def _build_context(
        self,
        question: str,
        hits: list[tuple[float, Chunk]],
        linked: list[Citation],
    ) -> list[Citation]:
        context: list[Citation] = self._dedupe(linked)[:4]
        for score, chunk in hits:
            if score < MIN_TEXT_SCORE or len(context) >= 10:
                continue
            if not self._relevant(question, chunk):
                continue
            snippet = chunk.text.strip()
            if len(snippet) > 300:
                snippet = snippet[:300] + "…"
            context.append(
                Citation(
                    label="",
                    entity_id=chunk.entity_id,
                    entity_type=chunk.entity_type,
                    name=chunk.title,
                    source_file=chunk.source_file,
                    source_field="content",
                    source_url=chunk.source_url,
                    evidence=snippet,
                    kind="text",
                )
            )
        return self._dedupe(context)

    def _linked_citations(self, question: str, limit: int = 4) -> list[Citation]:
        """按名称召回实体并展开 1 跳图谱事实，补齐纯文本检索召回不到的结构化证据。"""
        citations: list[Citation] = []
        for score, node in self.graph.search_entities(question, limit=limit):
            if score < 0.9:
                break
            citations.extend(self._context_citations(node))
            if len(citations) >= 10:
                break
        return self._dedupe(citations)[:10]

    def _aggregate_citations(self, question: str) -> list[Citation]:
        """线路统计、类别列举、区域分布和双项目对比的聚合证据。"""
        line = None
        for node in self.graph.nodes.values():
            if node.get("node_type") == "蜀道线路" and node.get("name") in question:
                line = node
                break

        # 双项目对比：把两个项目的批次、年份和地区放进同一条证据。
        pair = re.search(r"《([^》]+)》和《([^》]+)》", question)
        if pair:
            rows = []
            for name in pair.groups():
                row = next(
                    (r for r in self.graph.projects.values() if r.get("name") == name), None
                )
                rows.append(row)
            if all(rows):
                parts = []
                for row in rows:
                    regions = [
                        item.get("raw", "")
                        for item in (row.get("regions") or [])
                        if item.get("raw")
                    ]
                    parts.append(
                        f"《{row.get('name')}》为{row.get('batch', '')}"
                        f"（{row.get('batch_year', '')}年），申报地区为"
                        f"{regions[0] if regions else '未标注'}"
                    )
                project_id = next(
                    (pid for pid, row in self.graph.projects.items()
                     if row.get("name") == rows[0].get("name")),
                    "",
                )
                node = self.graph.nodes.get(
                    project_id,
                    {"node_id": project_id, "node_type": "非遗项目", "name": rows[0].get("name", "")},
                )
                return [self._node_citation(node, "；".join(parts) + "。", "aggregate_compare")]

        if line is None:
            return []
        line_name = line.get("name", "")
        rows = [
            self.graph.projects[pid]
            for pid in self._line_projects.get(line.get("node_id", ""), [])
            if pid in self.graph.projects
        ]
        if not rows:
            return []

        category = next((item for item in CATEGORIES if item in question), "")
        if category and any(key in question for key in ("列举", "有哪些", "哪些")):
            names = [row.get("name", "") for row in rows if row.get("category") == category][:5]
            if names:
                evidence = f"{line_name}沿线的{category}类项目包括：{'、'.join(names)}。"
                return [self._node_citation(line, evidence, "aggregate_category")]

        if any(key in question for key in ("分布", "地区", "哪里")):
            regions = Counter(
                (row.get("regions") or [{}])[0].get("raw", "")
                for row in rows
                if (row.get("regions") or [{}])[0].get("raw")
            )
            top = regions.most_common(3)
            evidence = f"{line_name}沿线项目主要分布在" + "、".join(
                f"{name}（{count}项）" for name, count in top
            ) + "。"
            return [self._node_citation(line, evidence, "aggregate_region")]

        if any(key in question for key in ("多少", "数量", "几个", "最多")):
            counts = Counter(row.get("category", "") for row in rows)
            top_category, top_count = counts.most_common(1)[0]
            examples = [
                row.get("name", "") for row in rows if row.get("category") == top_category
            ][:4]
            evidence = (
                f"{line_name}共关联{len(rows)}个非遗项目，其中{top_category}类最多，"
                f"共{top_count}项，代表项目有{'、'.join(examples)}。"
            )
            return [self._node_citation(line, evidence, "aggregate_stat")]

        return []

    def _context_citations(self, node: dict) -> list[Citation]:
        node_id = node.get("node_id", "")
        node_type = node.get("node_type", "")
        name = node.get("name", "")
        citations = [self._node_citation(node, self._node_summary(node), "name")]

        if node_type in PROJECT_TYPES:
            citations += self._relation_citations(node_id, "属于")[:1]
            citations += self._relation_citations(node_id, "公布于")[:1]
            if node_type == "非遗项目":
                for item in self.graph.project_items(node_id)[:2]:
                    value = item.get("region_raw") or item.get("protection_unit") or ""
                    if value:
                        citations.append(
                            self._node_citation(item, f"申报地区或单位：{value}", "region_raw")
                        )
                for person in self.graph.inheritors_of(node_id)[:2]:
                    citations.append(
                        self._node_citation(
                            person,
                            f"传承人{person.get('name', '')}传承《{name}》",
                            "project_id",
                        )
                    )
                for line in self.graph.project_lines(node_id)[:2]:
                    citations.append(
                        self._node_citation(
                            line, f"《{name}》属于蜀道{line.get('name', '')}", "shudao_lines"
                        )
                    )
            else:
                for edge in self.graph.out(node_id, "分布于")[:1]:
                    target = self.graph.nodes.get(edge.to_id, {})
                    if target:
                        citations.append(
                            self._node_citation(
                                target,
                                f"《{name}》分布于{target.get('name', '')}",
                                edge.source_field,
                            )
                        )
            return citations

        if node_type == "传承人":
            row = self.graph.inheritors.get(node_id, {})
            project_id = row.get("project_id", "")
            if project_id in self.graph.nodes:
                target = self.graph.nodes[project_id]
                citations.append(
                    self._node_citation(
                        target,
                        f"传承人{name}的代表性项目为《{target.get('name', '')}》",
                        "project_id",
                    )
                )
            region = row.get("region_raw") or row.get("province", "")
            if region:
                citations.append(
                    self._node_citation(node, f"传承人{name}，地区：{region}", "region_raw")
                )
            return citations

        for edge in (self.graph.out(node_id) + self.graph.inc(node_id))[:3]:
            other_id = edge.to_id if edge.from_id == node_id else edge.from_id
            target = self.graph.nodes.get(other_id)
            if target is None:
                continue
            citations.append(
                self._node_citation(
                    target,
                    edge.evidence
                    or f"{name} {edge.relation} {target.get('name', '')}",
                    edge.source_field,
                    source_url=edge.source_url,
                )
            )
        return citations

    def _node_summary(self, node: dict) -> str:
        node_id = node.get("node_id", "")
        node_type = node.get("node_type", "")
        name = node.get("name", "")
        row = (
            self.graph.projects.get(node_id)
            or self.graph.items.get(node_id)
            or self.graph.inheritors.get(node_id)
            or {}
        )
        if node_type in PROJECT_TYPES:
            level = node.get("level") or row.get("level", "")
            category = node.get("category") or row.get("category", "")
            batch = node.get("batch") or row.get("batch", "")
            year = node.get("batch_year") or row.get("batch_year", "")
            parts = [f"《{name}》是{level}{category}项目"]
            if batch:
                parts.append(f"批次为{batch}" + (f"（{year}年公布）" if year else ""))
            regions = [
                region.get("raw", "")
                for region in row.get("regions") or []
                if region.get("raw")
            ]
            if regions:
                parts.append(f"申报地区为{'、'.join(sorted(set(regions)))}")
            elif row.get("region_raw"):
                parts.append(f"申报地区为{row['region_raw']}")
            return "，".join(parts) + "。"
        if node_type == "传承人":
            level = node.get("level") or row.get("level", "")
            region = row.get("region_raw") or row.get("province", "")
            project = row.get("project_name", "")
            text = f"传承人{name}"
            if level:
                text += f"（{level}）"
            if region:
                text += f"，地区为{region}"
            if project:
                text += f"，代表性项目为《{project}》"
            return text + "。"
        if node_type == "线路节点":
            line = row.get("line", "") or node.get("line", "")
            kind = row.get("node_type", "") or node.get("node_type", "")
            admin = row.get("admin", "")
            text = f"{name}是{line}上的{kind}" if line else f"{name}是蜀道线路节点"
            if admin:
                text += f"，位于{admin}"
            evidence = row.get("evidence", "")
            if evidence:
                text += f"。{evidence}"
            return text.rstrip("。") + "。"
        if node_type == "蜀道线路":
            return f"{name}是蜀道主线路之一。"
        return f"{name}（{node_type}）。"

    # ---- 大模型生成校验 ---------------------------------------------------

    def _evidence_pack(self, citations: list[Citation]) -> list[dict[str, str]]:
        return [
            {
                "label": citation.label,
                "title": citation.name,
                "kind": citation.kind,
                "source": citation.source_file or citation.source_url,
                "text": citation.evidence or citation.name,
            }
            for citation in citations
            if citation.label
        ]

    def _explain_with_llm(self, question: str, citations: list[Citation]) -> str:
        if not self.use_llm or self.llm is None or not citations:
            return ""
        text = self.llm.explain(question, self._evidence_pack(citations))
        if not self._validate_text(text, citations, min_overlap=0.2):
            return ""
        return text

    def _validate_generation(self, generation: Generation | None, citations: list[Citation]) -> bool:
        if generation is None or not generation.sufficient:
            return False
        return self._validate_text(generation.answer, citations)

    def _validate_text(
        self,
        text: str,
        citations: list[Citation],
        *,
        min_overlap: float = 0.34,
    ) -> bool:
        """代码侧校验引用标签与证据支撑度，防止模型编造引用或超纲作答。"""
        answer = str(text or "").strip()
        if not answer:
            return False
        labels = set(re.findall(r"\[(C\d+)\]", answer))
        valid = {citation.label for citation in citations}
        if not labels or not labels <= valid:
            return False
        cited = [citation.evidence for citation in citations if citation.label in labels]
        return self._supported(answer, cited, min_overlap)

    def _supported(self, answer: str, evidence: list[str], min_overlap: float = 0.34) -> bool:
        cleaned = re.sub(r"\[C\d+\]", "", answer)
        terms = {
            term for term in tokenize(cleaned) if len(term) >= 2 and term not in STOP_TERMS
        }
        if not terms:
            return False
        evidence_terms = set(tokenize(" ".join(evidence)))
        overlap = len(terms & evidence_terms)
        if overlap / len(terms) < min_overlap:
            return False
        # 数字（年份、批次、数量）必须能在引用证据中找到，抑制改数字式幻觉。
        numbers = set(re.findall(r"\d{4}(?:年)?|\d+(?:\.\d+)?%?", cleaned))
        if numbers and self.mode != "no_numeric":
            evidence_text = " ".join(evidence)
            if any(number.rstrip("年") not in evidence_text for number in numbers):
                return False
        return True

    def _relevant_text(self, question: str, text: str) -> bool:
        terms = {term for term in tokenize(question) if len(term) >= 2 and term not in STOP_TERMS}
        if not terms:
            return False
        return bool(terms & set(tokenize(text)))

    def _relevant(self, question: str, chunk: Chunk) -> bool:
        """要求问题中的实义词至少有一个出现在证据片段中。"""
        return self._relevant_text(question, f"{chunk.title} {chunk.text}")

    # ---- 融合、引用与自检 -------------------------------------------------

    def _fuse(self, citations: list[Citation], hits: list[tuple[float, Chunk]]) -> list[Evidence]:
        ranked: list[tuple[float, Evidence]] = []
        for rank, citation in enumerate(citations, start=1):
            ranked.append(
                (
                    1.0 / (RRF_K + rank),
                    Evidence(
                        text=citation.evidence or f"{citation.name}（{citation.entity_type}）",
                        source=citation.source_file or citation.name,
                        kind=citation.kind,
                        score=round(1.0 / (RRF_K + rank), 6),
                        doc_id=citation.entity_id,
                    ),
                )
            )
        seen = {item.doc_id for _, item in ranked}
        for rank, (score, chunk) in enumerate(hits, start=1):
            key = chunk.para_id or chunk.doc_id
            if chunk.entity_id in seen or key in seen:
                continue
            seen.add(key)
            seen.add(chunk.entity_id)
            ranked.append(
                (
                    1.0 / (RRF_K + rank),
                    Evidence(
                        text=chunk.text[:300],
                        source=chunk.title or chunk.source_file,
                        kind="text",
                        score=round(score, 4),
                        doc_id=chunk.entity_id,
                        para_id=chunk.para_id,
                    ),
                )
            )
        ranked.sort(key=lambda pair: -pair[0])
        return [item for _, item in ranked[:8]]

    def _self_check(self, answer: str, citations: list[Citation], question_type: str) -> bool:
        if not answer.strip() or not citations:
            return False
        for citation in citations:
            if citation.entity_id not in self.graph.nodes and citation.kind == "graph":
                return False
        if question_type == "open":
            labels = {int(index) for index in re.findall(r"\[C(\d+)\]", answer)}
            return bool(labels) and labels <= set(range(1, len(citations) + 1))
        return True

    def _assign_labels(self, citations: list[Citation]) -> None:
        for index, citation in enumerate(citations, start=1):
            citation.label = f"C{index}"

    def _label(self, answer: Answer) -> None:
        self._assign_labels(answer.citations)

    def _dedupe(self, citations: list[Citation]) -> list[Citation]:
        seen: set[tuple[str, str]] = set()
        result: list[Citation] = []
        for citation in citations:
            key = (citation.entity_id, citation.source_field)
            if key in seen:
                continue
            seen.add(key)
            result.append(citation)
        return result

    def _node_citation(
        self,
        node: dict,
        evidence: str,
        source_field: str = "",
        *,
        source_url: str = "",
    ) -> Citation:
        node_id = node.get("node_id", "")
        url = source_url or node.get("source_url", "")
        if not url and node.get("node_type") == "非遗项目":
            url = self.graph.project_url(node_id)
        if not url and node.get("node_type") == "传承人":
            project_id = self.graph.inheritors.get(node_id, {}).get("project_id", "")
            if project_id:
                url = self.graph.project_url(project_id)
        return Citation(
            label="",
            entity_id=node_id,
            entity_type=node.get("node_type", ""),
            name=node.get("name", ""),
            source_file=node.get("source_file", ""),
            source_field=source_field,
            source_url=url,
            evidence=evidence,
            kind="graph",
        )

    def _relation_citations(self, node_id: str, relation: str) -> list[Citation]:
        citations: list[Citation] = []
        for edge in self.graph.out(node_id, relation):
            target = self.graph.nodes.get(edge.to_id)
            if target is None:
                continue
            citations.append(
                self._node_citation(
                    target,
                    edge.evidence or f"{self.graph.nodes[node_id].get('name', '')} {edge.relation} {target.get('name', '')}",
                    edge.source_field,
                    source_url=edge.source_url,
                )
            )
        return citations


def _normalize_answer(value: str) -> str:
    return re.sub(r"[《》\s]", "", str(value or ""))


def evaluate(
    settings: Settings | None = None,
    *,
    output_dir: Path | None = None,
    limit: int | None = None,
    use_llm: bool = False,
    mode: str = "full",
) -> dict[str, Any]:
    settings = settings or load_settings()
    if output_dir is None:
        output_dir = OUT_DIR if mode == "full" else OUT_DIR / "modes" / mode
    pipeline = RagPipeline(settings, use_llm=use_llm, mode=mode)
    questions = [
        json.loads(line)
        for line in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if limit:
        questions = questions[:limit]

    rows: list[dict[str, Any]] = []
    for question in questions:
        result = pipeline.answer(question["question"])
        expected = set(question.get("evidence") or [])
        got = set(result.evidence_entities)
        rows.append(
            {
                "id": question.get("id", ""),
                "question": question["question"],
                "question_type": question.get("question_type", ""),
                "expected_answer": question.get("answer", ""),
                "predicted_answer": result.answer,
                "answer_correct": _normalize_answer(result.answer)
                == _normalize_answer(question.get("answer", "")),
                "answer_contains": bool(_normalize_answer(question.get("answer", "")))
                and _normalize_answer(question.get("answer", ""))
                in _normalize_answer(result.answer),
                "expected_entities": sorted(expected),
                "evidence_entities": sorted(got),
                "entity_grounded": bool(expected) and expected <= got,
                "entity_hit": bool(expected & got),
                "citation_count": len(result.citations),
                "refused": result.refused,
                "verified": result.verified,
                "generator": result.generator,
                "latency_ms": result.latency_ms,
                "citations": [
                    {
                        "label": citation.label,
                        "entity_id": citation.entity_id,
                        "name": citation.name,
                        "source_file": citation.source_file,
                        "source_field": citation.source_field,
                        "source_url": citation.source_url,
                    }
                    for citation in result.citations
                ],
            }
        )

    total = len(rows)
    answered = [row for row in rows if not row["refused"]]
    cited = [row for row in rows if row["citation_count"] > 0]
    grounded = [row for row in rows if row["entity_grounded"]]
    hit = [row for row in rows if row["entity_hit"]]
    correct = [row for row in rows if row["answer_correct"]]
    contains = [row for row in rows if row["answer_contains"]]

    by_type: dict[str, dict[str, Any]] = {}
    for question_type in sorted({row["question_type"] for row in rows}):
        subset = [row for row in rows if row["question_type"] == question_type]
        by_type[question_type] = {
            "total": len(subset),
            "answered": sum(not row["refused"] for row in subset),
            "answer_accuracy": round(
                sum(row["answer_correct"] for row in subset) / len(subset), 4
            ),
            "citation_rate": round(
                sum(row["citation_count"] > 0 for row in subset) / len(subset), 4
            ),
            "entity_grounding_rate": round(
                sum(row["entity_grounded"] for row in subset) / len(subset), 4
            ),
        }

    generators: dict[str, int] = {}
    for row in rows:
        key = str(row.get("generator", "template"))
        generators[key] = generators.get(key, 0) + 1

    def ratio(count: int) -> float:
        return round(count / total, 4) if total else 0.0

    report = {
        "mode": mode,
        "total": total,
        "answered": len(answered),
        "refused": total - len(answered),
        "answer_accuracy": ratio(len(correct)),
        "answer_contains_rate": ratio(len(contains)),
        "citation_rate": ratio(len(cited)),
        "entity_grounding_rate": ratio(len(grounded)),
        "entity_hit_rate": ratio(len(hit)),
        "avg_latency_ms": round(
            sum(row["latency_ms"] for row in rows) / total, 2
        ) if total else 0.0,
        "generators": generators,
        "by_type": by_type,
        "acceptance": {
            "all_answered": len(answered) == total,
            "citation_rate_100": len(cited) == total,
            "entity_grounding_100": len(grounded) == total,
        },
    }
    report["acceptance"]["pass"] = all(report["acceptance"].values())

    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "answers.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    (output_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
