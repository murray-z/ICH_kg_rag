"""百炼（DashScope）大模型客户端与受约束的问答辅助。

本模块只负责“调用模型 + 解析结构化输出”，所有事实判定、引用校验与
拒答决策仍由 `pipeline` 中的确定性代码完成，保证答案可复现、可追溯。

模型默认使用 OpenAI 兼容接口：
``POST {DASHSCOPE_BASE_URL}/chat/completions``。
密钥从环境变量或项目根目录 `.env` 读取，不写入代码与日志。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from ..config import ROOT

LOGGER = logging.getLogger(__name__)

ENV_PATH = ROOT / ".env"
CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

INTENTS = (
    "project_category",
    "project_batch",
    "project_year",
    "project_region",
    "project_inheritors",
    "shudao_line",
    "cross_level",
    "comparison_year",
    "inheritor_project",
    "region_count",
    "open",
)

INTENT_DESCRIPTIONS = {
    "project_category": "询问某个非遗项目属于哪一类（十大门类）",
    "project_batch": "询问某个项目是第几批国家级代表性项目",
    "project_year": "询问某个项目是哪一年公布的",
    "project_region": "询问某个项目的申报地区或单位",
    "project_inheritors": "询问与某个项目相关的代表性传承人",
    "shudao_line": "询问某个项目属于蜀道哪条线路",
    "cross_level": "询问某个省级项目对应的国家级项目",
    "comparison_year": "比较两个项目的公布年份早晚",
    "inheritor_project": "询问某位传承人的代表性项目",
    "region_count": "统计某地区有多少项国家级代表性项目",
    "open": "介绍、特点、故事、价值等需要文本证据的开放问题",
}


class LLMError(RuntimeError):
    """模型调用失败（网络、鉴权、返回格式等）。"""


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """读取 `.env`，不覆盖已存在的环境变量（环境变量优先级更高）。"""
    path = path or ENV_PATH
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            values[key] = value
    return values


def env_value(name: str, default: str = "", values: dict[str, str] | None = None) -> str:
    if name in os.environ:
        return os.environ[name]
    values = values if values is not None else load_env_file()
    return values.get(name, default)


@dataclass
class LLMConfig:
    api_key: str = ""
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: str = "qwen-plus"
    temperature: float = 0.0
    timeout: float = 30.0
    max_retries: int = 2
    max_tokens: int = 900

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "LLMConfig":
        values = load_env_file()
        return cls(
            api_key=env_value("DASHSCOPE_API_KEY", values=values),
            base_url=env_value(
                "DASHSCOPE_BASE_URL",
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
                values,
            ).rstrip("/"),
            model=env_value("LLM_MODEL", "qwen-plus", values),
            temperature=float(env_value("LLM_TEMPERATURE", "0", values) or 0),
            timeout=float(env_value("LLM_TIMEOUT", "30", values) or 30),
            max_retries=int(env_value("LLM_MAX_RETRIES", "2", values) or 2),
            max_tokens=int(env_value("LLM_MAX_TOKENS", "900", values) or 900),
        )


@dataclass
class QueryPlan:
    """模型给出的查询理解结果；槽位仍需在本地图谱中解析验证。"""

    intent: str = "open"
    project: str = ""
    inheritor: str = ""
    region: str = ""
    entities: list[str] = field(default_factory=list)
    comparison: list[str] = field(default_factory=list)
    rewritten_query: str = ""
    confidence: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Generation:
    """模型基于证据生成的回答；引用标签由本地代码校验。"""

    answer: str = ""
    labels: list[str] = field(default_factory=list)
    sufficient: bool = False
    raw: dict[str, Any] = field(default_factory=dict)


class LLMClient(Protocol):
    available: bool

    def plan_query(self, question: str, candidates: list[dict[str, str]]) -> QueryPlan | None: ...

    def generate_answer(self, question: str, evidence: list[dict[str, str]]) -> Generation | None: ...

    def explain(self, question: str, evidence: list[dict[str, str]]) -> str: ...


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = CODE_FENCE_RE.sub("", str(text or "").strip()).strip()
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("模型返回不是合法 JSON")
        try:
            payload = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:  # noqa: TRY003
            raise LLMError("模型返回不是合法 JSON") from exc
    if not isinstance(payload, dict):
        raise LLMError("模型返回的 JSON 顶层不是对象")
    return payload


def _clean_str(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"null", "none", "无", "未知", "不适用"}:
        return ""
    return text


def _clean_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in (_clean_str(entry) for entry in value) if item]


_PLAN_SYSTEM = """你是蜀道非物质文化遗产知识图谱的查询理解模块。
你的唯一任务是把用户问题解析为结构化意图与实体槽位，不回答问题本身。
规则：
1. 只能从“候选实体”中选择实体名称，不得编造或改写名称；没有匹配时留空。
2. intent 必须从给定意图列表中选择；无法归入结构化意图时用 open。
3. 如果问题是介绍、特点、故事、价值、影响等描述型问题，intent 用 open。
4. 只输出一个 JSON 对象，不要输出解释或 Markdown。"""

_PLAN_SCHEMA = """输出 JSON 结构：
{
  "intent": "project_category",
  "project": "候选实体中的项目全名或空字符串",
  "inheritor": "候选实体中的传承人姓名或空字符串",
  "region": "行政区名称或空字符串",
  "entities": ["候选实体中的名称"],
  "comparison": ["需要比较的两个项目名"],
  "rewritten_query": "用于文本检索的改写查询，保留关键实体",
  "confidence": 0.0
}"""

_GENERATE_SYSTEM = """你是蜀道非物质文化遗产知识库的问答助手。
必须严格遵守：
1. 只能依据“证据”作答，不得使用证据之外的知识、不得推测。
2. 每个事实句末尾必须标注所依据的证据编号，如 [C1] 或 [C1][C3]。
3. 证据不足以回答时，把 sufficient 设为 false，answer 留空。
4. 回答简洁、准确，使用中文，不超过 4 句。
5. 只输出一个 JSON 对象，不要输出 Markdown。"""

_GENERATE_SCHEMA = """输出 JSON 结构：
{
  "sufficient": true,
  "answer": "带 [C1] 引用标记的回答",
  "citations": ["C1"]
}"""


class DashScopeLLM:
    """百炼 OpenAI 兼容接口的最小客户端。"""

    def __init__(self, config: LLMConfig | None = None, client: httpx.Client | None = None) -> None:
        self.config = config or LLMConfig.from_env()
        self._client = client
        self._owns_client = client is None

    @property
    def available(self) -> bool:
        return self.config.available

    @classmethod
    def from_env(cls) -> "DashScopeLLM":
        return cls(LLMConfig.from_env())

    # ---- 底层调用 ---------------------------------------------------------

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.config.timeout)
            self._owns_client = True
        return self._client

    def close(self) -> None:
        if self._client is not None and self._owns_client:
            self._client.close()
            self._client = None

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        if not self.available:
            raise LLMError("未配置 DASHSCOPE_API_KEY")
        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                response = self._http().post(url, headers=headers, json=payload)
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise LLMError(f"模型服务返回 {response.status_code}")
                response.raise_for_status()
                data = response.json()
                return str(data["choices"][0]["message"]["content"])
            except httpx.HTTPStatusError as exc:
                # 鉴权、参数等 4xx 错误无需重试，直接回退到离线流程。
                last_error = exc
                break
            except (httpx.HTTPError, KeyError, IndexError, ValueError, LLMError) as exc:
                last_error = exc
                if attempt < self.config.max_retries:
                    time.sleep(min(1.5 * (attempt + 1), 4.0))
                    continue
                break
        LOGGER.warning("大模型调用失败：%s", last_error)
        raise LLMError(str(last_error) if last_error else "模型调用失败")

    def chat_json(self, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
        return _extract_json(self.chat(messages, **kwargs))

    # ---- 查询理解 ---------------------------------------------------------

    def plan_query(self, question: str, candidates: list[dict[str, str]]) -> QueryPlan | None:
        if not self.available:
            return None
        intent_lines = "\n".join(f"- {key}: {value}" for key, value in INTENT_DESCRIPTIONS.items())
        candidate_text = "\n".join(
            f"- {item.get('name', '')}（{item.get('type', '')}"
            f"{'，' + item['level'] if item.get('level') else ''}"
            f"{'，' + item['category'] if item.get('category') else ''}）"
            for item in candidates
        ) or "（无候选实体）"
        user = (
            f"问题：{question}\n\n"
            f"可选意图：\n{intent_lines}\n\n"
            f"候选实体：\n{candidate_text}\n\n"
            f"{_PLAN_SCHEMA}"
        )
        try:
            payload = self.chat_json(
                [
                    {"role": "system", "content": _PLAN_SYSTEM},
                    {"role": "user", "content": user},
                ],
                temperature=0.0,
                max_tokens=300,
            )
        except LLMError:
            return None
        intent = _clean_str(payload.get("intent"))
        if intent not in INTENTS:
            return None
        try:
            confidence = float(payload.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        return QueryPlan(
            intent=intent,
            project=_clean_str(payload.get("project")),
            inheritor=_clean_str(payload.get("inheritor")),
            region=_clean_str(payload.get("region")),
            entities=_clean_list(payload.get("entities")),
            comparison=_clean_list(payload.get("comparison")),
            rewritten_query=_clean_str(payload.get("rewritten_query")),
            confidence=max(0.0, min(1.0, confidence)),
            raw=payload,
        )

    # ---- 证据约束生成 -----------------------------------------------------

    def generate_answer(self, question: str, evidence: list[dict[str, str]]) -> Generation | None:
        if not self.available or not evidence:
            return None
        evidence_text = "\n\n".join(
            f"[{item.get('label', '')}] 标题：{item.get('title', '')}\n"
            f"类型：{item.get('kind', '')}｜来源：{item.get('source', '')}\n"
            f"内容：{item.get('text', '')}"
            for item in evidence
        )
        user = (
            f"问题：{question}\n\n"
            f"证据：\n{evidence_text}\n\n"
            "请判断证据是否足以回答。若足以回答，给出带引用标记的简洁回答；"
            "若不足，sufficient 设为 false。\n\n"
            f"{_GENERATE_SCHEMA}"
        )
        try:
            payload = self.chat_json(
                [
                    {"role": "system", "content": _GENERATE_SYSTEM},
                    {"role": "user", "content": user},
                ],
                temperature=0.0,
            )
        except LLMError:
            return None
        sufficient = bool(payload.get("sufficient"))
        labels = _clean_list(payload.get("citations"))
        if not labels:
            labels = sorted(set(re.findall(r"\[(C\d+)\]", _clean_str(payload.get("answer")))))
        return Generation(
            answer=_clean_str(payload.get("answer")),
            labels=labels,
            sufficient=sufficient,
            raw=payload,
        )

    def explain(self, question: str, evidence: list[dict[str, str]]) -> str:
        if not self.available or not evidence:
            return ""
        evidence_text = "\n".join(
            f"[{item.get('label', '')}] {item.get('text', '')}" for item in evidence
        )
        user = (
            f"问题：{question}\n\n"
            f"证据：\n{evidence_text}\n\n"
            "请用不超过 2 句话解释答案，只能使用上述证据，"
            "每句话末尾标注引用编号（如 [C1]），不要输出 JSON 以外的内容。"
        )
        try:
            text = self.chat(
                [
                    {
                        "role": "system",
                        "content": "你只依据证据作答，逐句标注 [C1] 形式的引用；证据不足时只回复空字符串。",
                    },
                    {"role": "user", "content": user},
                ],
                temperature=0.0,
                max_tokens=200,
            )
        except LLMError:
            return ""
        return " ".join(str(text or "").split()).strip('"')
