"""大模型增强路径测试：查询理解、实体链接、受约束生成与引用校验。"""

from __future__ import annotations

from ichkg.rag.llm import Generation, QueryPlan
from ichkg.rag.pipeline import RagPipeline

from test_rag import _fixture


class StubLLM:
    available = True

    def __init__(self, plan=None, generation=None, explanation=""):
        self._plan = plan
        self._generation = generation
        self._explanation = explanation
        self.planned = False

    def plan_query(self, question, candidates):
        self.planned = True
        self.candidates = candidates
        return self._plan

    def generate_answer(self, question, evidence):
        return self._generation

    def explain(self, question, evidence):
        return self._explanation


def test_llm_plan_links_paraphrased_question(tmp_path):
    llm = StubLLM(
        plan=QueryPlan(intent="project_category", project="剑门豆腐制作技艺", confidence=0.9),
        explanation="《剑门豆腐制作技艺》属于传统技艺 [C1]。",
    )
    pipeline = RagPipeline(_fixture(tmp_path), llm=llm)
    assert pipeline.use_llm

    answer = pipeline.answer("剑门豆腐制作技艺归到哪个门类？")
    assert answer.answer == "传统技艺"
    assert answer.question_type == "project_category"
    assert answer.generator == "llm"
    assert llm.planned
    assert "proj_nat_b" in answer.evidence_entities


def test_llm_open_answer_is_grounded_and_cited(tmp_path):
    class EchoLLM(StubLLM):
        def generate_answer(self, question, evidence):
            item = next(entry for entry in evidence if entry["kind"] == "text")
            text = item["text"][:30]
            return Generation(
                answer=f"{text} [{item['label']}]",
                labels=[item["label"]],
                sufficient=True,
            )

    pipeline = RagPipeline(_fixture(tmp_path), llm=EchoLLM())
    answer = pipeline.answer("剑门豆腐的制作特点是什么？")
    assert not answer.refused
    assert answer.generator == "llm"
    assert answer.answer.endswith("]")
    assert answer.citations


def test_hallucinated_citation_falls_back_to_template(tmp_path):
    llm = StubLLM(
        generation=Generation(
            answer="剑门豆腐由外星人传授 [C99]。", labels=["C99"], sufficient=True
        )
    )
    pipeline = RagPipeline(_fixture(tmp_path), llm=llm)
    answer = pipeline.answer("剑门豆腐的制作特点是什么？")
    assert answer.generator == "template"
    assert answer.answer.startswith("根据公开资料")
    assert not answer.refused


def test_hallucinated_number_falls_back_to_template(tmp_path):
    class FakeYearLLM(StubLLM):
        def generate_answer(self, question, evidence):
            item = next(entry for entry in evidence if entry["kind"] == "text")
            return Generation(
                answer=f"剑门豆腐制作技艺于 2009 年列入名录 [{item['label']}]。",
                labels=[item["label"]],
                sufficient=True,
            )

    pipeline = RagPipeline(_fixture(tmp_path), llm=FakeYearLLM())
    answer = pipeline.answer("剑门豆腐的制作特点是什么？")
    assert answer.generator == "template"
    assert answer.answer.startswith("根据公开资料")


def test_insufficient_generation_is_refused(tmp_path):
    llm = StubLLM(generation=Generation(sufficient=False))
    pipeline = RagPipeline(_fixture(tmp_path), llm=llm)
    answer = pipeline.answer("剑门豆腐的制作特点是什么？")
    assert answer.refused
    assert answer.citations == []
    assert "证据不足" in answer.answer


def test_invalid_explanation_is_dropped(tmp_path):
    llm = StubLLM(
        plan=None,
        explanation="这是一条没有证据支撑的解释 [C9]。",
    )
    pipeline = RagPipeline(_fixture(tmp_path), llm=llm)
    answer = pipeline.answer("《剑门关传说》属于哪一类非物质文化遗产？")
    assert answer.answer == "民间文学"
    assert answer.explanation == ""
    assert answer.generator == "template"
