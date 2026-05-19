from __future__ import annotations

import json
import os
from typing import Any
from urllib import error, request

from .analysis import normalize_space
from .config import float_from_env, int_from_env, str_from_env


DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


class LLMServiceError(RuntimeError):
    """Raised when the configured LLM API cannot produce an answer."""


def answer_with_sources(question: str, sources: list[dict[str, Any]]) -> str:
    mode = str_from_env("SECOND_BRAIN_LLM_MODE", "mock", "llm.mode").strip().lower()
    if mode in {"api", "openai", "openai-compatible"}:
        try:
            return api_answer(question, sources)
        except LLMServiceError as exc:
            return mock_answer(question, sources) + f"\n\nAPI 调用失败，已回退到本地 mock 回答：{exc}"
    return mock_answer(question, sources)


def api_answer(question: str, sources: list[dict[str, Any]]) -> str:
    api_key = str_from_env("SECOND_BRAIN_LLM_API_KEY", "", "llm.api_key").strip()
    if not api_key:
        raise LLMServiceError("缺少 SECOND_BRAIN_LLM_API_KEY 或 config.json 中的 llm.api_key")

    payload = {
        "model": str_from_env("SECOND_BRAIN_LLM_MODEL", DEFAULT_MODEL, "llm.model").strip() or DEFAULT_MODEL,
        "messages": build_messages(question, sources),
        "temperature": float_from_env("SECOND_BRAIN_LLM_TEMPERATURE", 0.2, "llm.temperature"),
        "stream": False,
    }
    max_tokens = int_from_env("SECOND_BRAIN_LLM_MAX_TOKENS", 0, "llm.max_tokens")
    if max_tokens > 0:
        payload["max_tokens"] = max_tokens

    data = post_chat_completion(
        payload,
        api_key=api_key,
        base_url=str_from_env("SECOND_BRAIN_LLM_BASE_URL", DEFAULT_BASE_URL, "llm.base_url").strip() or DEFAULT_BASE_URL,
        timeout=float_from_env("SECOND_BRAIN_LLM_TIMEOUT", 45.0, "llm.timeout"),
    )
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMServiceError("API 返回格式不符合 chat completions 兼容协议") from exc
    content = normalize_space(str(content))
    if not content:
        raise LLMServiceError("API 返回了空回答")
    return content


def build_messages(question: str, sources: list[dict[str, Any]]) -> list[dict[str, str]]:
    source_text = "\n\n".join(
        f"[{source['index']}] 文件：{source['file']}；课程：{source['course']}\n{normalize_space(source.get('snippet', ''))}"
        for source in sources
    )
    if not source_text:
        source_text = "当前没有检索到可用来源。"
    return [
        {
            "role": "system",
            "content": (
                "你是大学课程资料库的问答助手。只根据用户提供的来源片段回答，"
                "不要编造资料库中没有的内容。回答要使用中文，简洁但足够解释清楚。"
                "引用依据时使用 [1]、[2] 这样的来源编号。"
                "如果来源不足，直接说明资料库中没有足够依据。"
            ),
        },
        {
            "role": "user",
            "content": f"问题：{normalize_space(question)}\n\n来源片段：\n{source_text}",
        },
    ]


def post_chat_completion(payload: dict[str, Any], api_key: str, base_url: str, timeout: float) -> dict[str, Any]:
    url = chat_completion_url(base_url)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise LLMServiceError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except error.URLError as exc:
        raise LLMServiceError(str(exc.reason)) from exc
    except TimeoutError as exc:
        raise LLMServiceError("请求超时") from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMServiceError("API 返回的不是合法 JSON") from exc


def chat_completion_url(base_url: str) -> str:
    normalized = base_url.rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions"


def mock_answer(question: str, sources: list[dict[str, Any]]) -> str:
    clean_question = normalize_space(question)
    if not sources:
        return "当前资料库中没有找到足够依据回答这个问题。请先导入相关课程资料，或换一个更具体的概念。"

    lines = []
    for source in sources:
        snippet = normalize_space(source.get("snippet", ""))
        lines.append(
            f"[{source['index']}] {snippet}\n"
            f"来源文件：{source['file']}（课程：{source['course']}）"
        )
    return (
        f"根据资料库中与“{clean_question}”最相关的片段，结论如下：\n"
        + "\n".join(lines)
        + "\n\n以上回答只使用检索到的课程资料片段；需要更完整解释时，建议打开来源文件继续阅读。"
    )
