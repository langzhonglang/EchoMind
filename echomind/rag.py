"""RAG 最小链路：检索 → 上下文组织 → 生成 → 引用校验。"""
from __future__ import annotations

import json
import re
from typing import Any

from .knowledge import KnowledgeBase
from .llm import CloudLLM, LLMError, MockLLM
from .prompts import direct_messages, rag_messages
from .textutil import extract_json, now_ms, tokenize, truncate


class RAG:
    def __init__(self, kb: KnowledgeBase, llm: CloudLLM | MockLLM):
        self.kb = kb
        self.llm = llm

    def retrieve(self, question: str, k: int = 4) -> list[dict]:
        return self.kb.search(question, k=k)

    def answer(
        self,
        question: str,
        *,
        k: int = 4,
        version: str = "v2",
        history: list[dict] | None = None,
        include_trace: bool = True,
    ) -> dict:
        started = now_ms()
        hits = self.retrieve(question, k=k)
        trace = []
        if include_trace:
            trace.append({
                "step": "retrieve",
                "tool": "search_knowledge",
                "status": "ok" if hits else "empty",
                "ms": now_ms() - started,
                "detail": f"Top-{len(hits)}：" + "、".join(f"{h['chunk_id']}({h['score']:.2f})" for h in hits) if hits else "无片段超过阈值 0.16",
            })
        if not hits:
            return {
                "sufficient": False,
                "answer": "资料不足，无法确认这个问题。当前知识库只覆盖情绪/能量、场景设计、歌单结构、追问边界和曲库引用规则；这个问题不在资料范围内。",
                "citations": [],
                "citation_valid": True,
                "hits": [],
                "context": "",
                "messages": [],
                "usage": {},
                "latency_ms": now_ms() - started,
                "provider": getattr(self.llm, "provider", "unknown"),
                "model": getattr(self.llm, "last_model", ""),
                "prompt_version": version,
                "skipped_llm": True,
                "reason": "retrieval_gate",
                "trace": trace,
            }

        context = KnowledgeBase.format_context(hits)
        messages = rag_messages(question, context, version=version, history=history)
        usage: dict = {}
        error = ""
        if isinstance(self.llm, MockLLM):
            parsed = extractive_answer(question, context)
            latency = max(1, now_ms() - started)
            model = "rule-fallback"
        else:
            try:
                response = self.llm.complete(messages, json_mode=True)
                latency = response.latency_ms
                usage = response.usage or {}
                model = response.raw_model or response.model
                parsed = extract_json(response.content)
            except (LLMError, ValueError, json.JSONDecodeError) as exc:
                error = str(exc)
                parsed = extractive_answer(question, context)
                latency = now_ms() - started
                model = "extractive-fallback"
                usage = {}
                trace.append({
                    "step": "generate",
                    "tool": "llm",
                    "status": "fallback",
                    "ms": latency,
                    "detail": truncate(error, 160),
                })

        if not isinstance(parsed, dict):
            parsed = extractive_answer(question, context)
            error = error or "模型没有返回 JSON 对象"

        answer = str(parsed.get("answer") or "").strip()
        citations = parsed.get("citations") if isinstance(parsed.get("citations"), list) else []
        citations = [str(c) for c in citations if re.fullmatch(r"K[1-9]\d*", str(c))]
        sufficient = bool(parsed.get("sufficient", True))
        valid_ids = {f"K{i}" for i in range(1, len(hits) + 1)}
        citation_valid = all(c in valid_ids for c in citations)
        cited_in_text = set(re.findall(r"\[(K[1-9]\d*)\]", answer))
        if cited_in_text and not citations:
            citations = sorted(cited_in_text)
            citation_valid = all(c in valid_ids for c in citations)
        if citations and not any(c in answer for c in citations):
            # 引用存在但正文没标号：补到末尾，保证用户能看到出处
            answer = answer.rstrip() + " " + "".join(f"[{c}]" for c in citations)
        if not citation_valid:
            trace.append({
                "step": "validate_citations",
                "tool": "citation_check",
                "status": "failed",
                "ms": 0,
                "detail": "模型引用了未检索到的编号：" + "、".join(c for c in citations if c not in valid_ids),
            })
            parsed2 = extractive_answer(question, context)
            answer = parsed2["answer"]
            citations = parsed2["citations"]
            citation_valid = True
            error = error or "citation_invalid"
        elif sufficient and not citations:
            # 有资料但模型没有引用：降级为抽取式，避免“有结论无出处”
            parsed2 = extractive_answer(question, context)
            answer = parsed2["answer"]
            citations = parsed2["citations"]
            citation_valid = True
            error = error or "missing_citations"

        if not answer:
            answer = "资料不足，无法确认这个问题。"
            sufficient = False
        if not sufficient and not answer.startswith("资料不足"):
            answer = "资料不足，无法确认：" + answer

        if include_trace:
            trace.append({
                "step": "generate",
                "tool": "llm",
                "status": "ok" if not error else "degraded",
                "ms": latency,
                "detail": f"{model}；引用 {','.join(citations) if citations else '无'}",
            })
            trace.append({
                "step": "validate_citations",
                "tool": "citation_check",
                "status": "ok" if citation_valid else "failed",
                "ms": 0,
                "detail": f"引用编号均来自本次 Top-k：{', '.join(citations)}" if citations else "本次回答没有使用知识片段",
            })

        for i, hit in enumerate(hits, 1):
            hit["id"] = f"K{i}"
            hit["title"] = hit.get("doc_title", "")
            hit["snippet"] = hit.get("snippet") or truncate(hit.get("text", ""), 120)
        citation_details = [h for h in hits if h["id"] in citations]
        return {
            "sufficient": sufficient,
            "answer": answer,
            "citations": citations,
            "citation_valid": citation_valid,
            "citation_details": citation_details,
            "hits": hits,
            "context": context,
            "messages": messages,
            "usage": usage,
            "latency_ms": max(latency, now_ms() - started),
            "provider": getattr(self.llm, "provider", "unknown"),
            "model": model,
            "prompt_version": version,
            "skipped_llm": False,
            "error": error,
            "trace": trace,
        }

    def answer_direct(self, question: str) -> dict:
        """对比实验用：不提供检索资料。"""
        started = now_ms()
        messages = direct_messages(question)
        try:
            if isinstance(self.llm, MockLLM):
                parsed = {
                    "sufficient": False,
                    "answer": "离线规则模式不提供无资料回答，因此本组仅用于链路测试。",
                    "citations": [],
                    "reason": "mock",
                }
                usage = {}
                latency = 1
                model = "rule-fallback"
            else:
                response = self.llm.complete(messages, json_mode=True)
                parsed = extract_json(response.content)
                usage = response.usage or {}
                latency = response.latency_ms
                model = response.raw_model or response.model
        except (LLMError, ValueError, json.JSONDecodeError) as exc:
            parsed = {"sufficient": False, "answer": "模型调用失败：" + truncate(exc, 120), "citations": [], "reason": "error"}
            usage = {}
            latency = now_ms() - started
            model = "error"
        if not isinstance(parsed, dict):
            parsed = {"sufficient": False, "answer": "模型没有返回合法 JSON。", "citations": []}
        return {
            "sufficient": bool(parsed.get("sufficient", True)),
            "answer": str(parsed.get("answer") or ""),
            "citations": [],
            "citation_valid": True,
            "hits": [],
            "usage": usage,
            "latency_ms": latency,
            "provider": getattr(self.llm, "provider", "unknown"),
            "model": model,
            "prompt_version": "direct-v1",
            "skipped_llm": False,
            "messages": messages,
        }


def _parse_context(context: str) -> list[tuple[str, str]]:
    parts = re.split(r"\n(?=\[K[1-9]\d*\])", context.strip())
    out = []
    for part in parts:
        m = re.match(r"\[(K[1-9]\d*)\]\s*(.*)", part, re.S)
        if not m:
            continue
        out.append((m.group(1), m.group(2).strip()))
    return out


def extractive_answer(question: str, context: str, mock: bool = False) -> dict:
    """从检索片段抽取最相关句子，作为引用失败/离线时的安全降级。"""
    q_tokens = [t for t in tokenize(question) if len(t) >= 2]
    blocks = _parse_context(context)
    scored: list[tuple[float, str, str]] = []
    for cid, text in blocks:
        # 去掉来源行，只保留正文
        body = text.split("\n", 1)[1] if "\n" in text else text
        for sentence in re.split(r"(?<=[。！？!?；;])\s*", body):
            sentence = sentence.strip()
            if len(sentence) < 8:
                continue
            overlap = sum(1 for tok in q_tokens if tok in sentence)
            if overlap:
                scored.append((overlap / max(1, len(q_tokens)), cid, sentence))
    scored.sort(key=lambda x: -x[0])
    picked = []
    used = set()
    for _, cid, sentence in scored:
        key = (cid, sentence)
        if key in used:
            continue
        used.add(key)
        picked.append((cid, sentence))
        if len(picked) >= 3:
            break
    if not picked:
        return {
            "sufficient": False,
            "answer": "资料不足，无法确认这个问题。检索到的片段没有直接支持答案的句子。",
            "citations": [],
            "reason": "extractive_no_match" + ("（离线模式）" if mock else ""),
        }
    text = "根据知识库：" + " ".join(f"{s} [{cid}]" for cid, s in picked)
    return {
        "sufficient": True,
        "answer": text[:500],
        "citations": sorted({cid for cid, _ in picked}),
        "reason": "extractive_fallback" + ("（离线模式）" if mock else ""),
    }
