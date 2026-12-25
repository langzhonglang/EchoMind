"""Agent：规划 → 知识检索 → 曲库检索 → 歌单构建 → 文案生成。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .catalog import Catalog, to_public_track
from .config import Settings
from .knowledge import KnowledgeBase
from .llm import CloudLLM, LLMError, MockLLM
from .planner import fallback_plan, is_out_of_scope, normalize_plan, PlanError
from .playlist import build_playlist, public_playlist
from .prompts import compose_messages, plan_messages
from .rag import RAG
from .textutil import extract_json, now_ms, safe_float, safe_int, truncate


@dataclass
class AgentResult:
    ok: bool
    kind: str
    payload: dict


class Agent:
    def __init__(self, settings: Settings, catalog: Catalog, kb: KnowledgeBase, llm: CloudLLM | MockLLM):
        self.settings = settings
        self.catalog = catalog
        self.kb = kb
        self.llm = llm
        self.rag = RAG(kb, llm)

    # ---------------- 健康信息 ----------------
    def health(self) -> dict:
        return {
            "ok": True,
            "service": "EchoMind Agent API",
            "version": "2.0.0",
            "provider": getattr(self.llm, "provider", "unknown"),
            "model": getattr(self.llm, "last_model", "") or self.settings.model,
            "model_configured": self.settings.model,
            "last_error": getattr(self.llm, "last_error", ""),
            "last_latency_ms": getattr(self.llm, "last_latency_ms", 0),
            "knowledge": self.kb.stats,
            "catalog": self.catalog.stats,
            "settings": self.settings.public_dict(),
        }

    # ---------------- 主入口 ----------------
    def handle(self, mode: str, query: str, filters: dict | None = None, **kwargs: Any) -> dict:
        mode = (mode or "auto").strip().lower()
        if mode == "ask" or (mode == "auto" and _looks_like_question(query)):
            return self.ask(query, k=safe_int(kwargs.get("top_k"), self.settings.top_k))
        return self.generate(query, filters or {}, plan_version=str(kwargs.get("plan_version") or "v2"))

    # ---------------- 歌单生成 ----------------
    def generate(self, query: str, filters: dict, plan_version: str = "v2") -> dict:
        started = now_ms()
        trace: list[dict] = []
        filters = clean_filters(filters)
        provider = getattr(self.llm, "provider", "unknown")
        plan_fallback = False
        plan_response = None

        t0 = now_ms()
        if provider == "mock":
            plan = fallback_plan(query, filters, note="mock")
        else:
            try:
                messages = plan_messages(query, filters, version=plan_version)
                plan_response = self.llm.complete(messages, json_mode=True)
                plan = normalize_plan(extract_json(plan_response.content), query, filters, note="llm")
            except (LLMError, PlanError, ValueError, json.JSONDecodeError) as exc:
                plan_fallback = True
                plan = fallback_plan(query, filters, note="fallback")
                trace.append({
                    "step": "plan", "tool": "llm_plan", "status": "fallback",
                    "ms": now_ms() - t0, "detail": truncate(exc, 180),
                })
        if not any(item["step"] == "plan" for item in trace):
            trace.append({
                "step": "plan", "tool": "llm_plan", "status": "ok",
                "ms": now_ms() - t0,
                "detail": f"intent={plan['intent']}；moods={plan['moods']}；scenes={plan['scenes']}；energy={plan['energy']}",
            })

        if plan["intent"] == "clarify":
            return self._result("clarify", {
                "answer": plan.get("clarification") or "能再补充一个场景或情绪吗？",
                "plan": plan, "agent_trace": trace,
                "metrics": self._metrics(started, plan_response, provider, plan_fallback, plan_version),
            })
        if plan["intent"] == "out_of_scope":
            return self._result("refusal", {
                "answer": "这个问题超出音乐推荐的范围。我可以帮你按情绪、场景和能量生成歌单，但不能提供医疗诊断、歌词全文或音频下载。",
                "plan": plan, "agent_trace": trace,
                "metrics": self._metrics(started, plan_response, provider, plan_fallback, plan_version),
            })

        # 工具 1：检索策展知识
        t1 = now_ms()
        kb_query = build_kb_query(plan)
        hits = self.kb.search(kb_query, k=min(3, self.settings.top_k))
        trace.append({
            "step": "search_knowledge", "tool": "search_knowledge", "status": "ok" if hits else "empty",
            "ms": now_ms() - t1,
            "detail": "、".join(f"{h['chunk_id']}({h['score']:.2f})" for h in hits) if hits else f"query=“{kb_query}” 无命中",
        })

        # 工具 2：检索曲库
        t2 = now_ms()
        candidates = self.catalog.search(plan, limit=24, variation=safe_float(filters.get("variation"), 0.0))
        trace.append({
            "step": "search_catalog", "tool": "search_songs", "status": "ok" if candidates else "empty",
            "ms": now_ms() - t2, "detail": f"返回 {len(candidates)} 首候选，最高分 {candidates[0]['_score']:.1f}" if candidates else "候选为空",
        })
        if not candidates:
            return self._result("error", {
                "answer": "曲库里没有可用歌曲，无法生成歌单。",
                "plan": plan, "agent_trace": trace,
                "metrics": self._metrics(started, plan_response, provider, plan_fallback, plan_version),
            })

        # 工具 3：多样性重排
        t3 = now_ms()
        built = build_playlist(plan, candidates, count=plan["count"])
        trace.append({
            "step": "build_playlist", "tool": "build_playlist", "status": "ok",
            "ms": now_ms() - t3,
            "detail": f"{built['stats']['count']} 首；歌手 {built['stats']['artists']} 位；风格 {built['stats']['genres']} 种；"
                      f"每歌手上限 {built['constraints']['max_per_artist']}",
        })

        # 工具 4：文案生成（不参与选歌）
        t4 = now_ms()
        context = KnowledgeBase.format_context(hits)
        citations = KnowledgeBase.citations(hits)
        compose = self._compose(query, plan, built["tracks"], context, citations)
        note_fallbacks = sum(1 for t in built["tracks"] if t.get("note_source") == "fallback")
        trace.append({
            "step": "compose", "tool": "llm_compose" if self.settings.compose_with_llm else "template_compose", "status": "ok" if compose["ok"] else "fallback",
            "ms": now_ms() - t4,
            "detail": f"{compose['source']}；{len(compose['track_notes'])} 条单曲说明；引用 {','.join(compose['citation_ids']) or '无'}",
        })
        trace.append({
            "step": "validate", "tool": "output_validator", "status": "ok",
            "ms": 0,
            "detail": f"匹配度单调={built['constraints']['match_monotonic']}；歌手上限={built['constraints']['artist_ok']}；"
                      f"单曲说明 {len(built['tracks'])}/{built['stats']['count']}；兜底说明 {note_fallbacks}",
        })

        # 把文案写回曲目
        for track in built["tracks"]:
            track["note"] = compose["track_notes"].get(track["id"], "")
            track["note_source"] = compose["note_sources"].get(track["id"], "fallback")

        payload_playlist = public_playlist(built)
        metrics = self._metrics(started, plan_response, provider, plan_fallback, plan_version)
        if provider != "mock":
            metrics["llm_calls"] = (1 if plan_response else 0) + (1 if self.settings.compose_with_llm and compose.get("ok") else 0)
        used_ids = set(compose.get("citation_ids") or [])
        used_citations = [c for c in citations if c["id"] in used_ids]
        return self._result("playlist", {
            "title": compose["title"],
            "summary": compose["summary"],
            "plan": plan,
            "playlist": payload_playlist,
            "citations": used_citations or citations[:1],
            "retrieved_citations": citations,
            "knowledge_query": kb_query,
            "agent_trace": trace,
            "metrics": metrics,
        })

    def _compose(self, query: str, plan: dict, tracks: list[dict], context: str, citations: list[dict]) -> dict:
        fallback = deterministic_compose(plan, tracks, citations)
        provider = getattr(self.llm, "provider", "unknown")
        if provider == "mock" or not self.settings.compose_with_llm:
            for track in tracks:
                track["note_source"] = "template"
            return {"ok": True, "source": "template-composer", **fallback}

        try:
            response = self.llm.complete(compose_messages(query, plan, tracks, context), json_mode=True)
            raw = extract_json(response.content)
            if not isinstance(raw, dict):
                raise ValueError("compose 不是 JSON 对象")
            title = str(raw.get("title") or "").strip()[:30]
            summary = str(raw.get("summary") or "").strip()[:400]
            notes_raw = raw.get("track_notes") if isinstance(raw.get("track_notes"), dict) else {}
            ids = raw.get("citation_ids") if isinstance(raw.get("citation_ids"), list) else []
            valid_ids = {c["id"] for c in citations}
            citation_ids = [str(c) for c in ids if str(c) in valid_ids]
            # 正文里出现但字段没列出的引用也纳入
            for cid in re.findall(r"\[(K[1-9]\d*)\]", summary):
                if cid in valid_ids and cid not in citation_ids:
                    citation_ids.append(cid)
            if not title or not summary:
                raise ValueError("compose 缺少 title/summary")
            if citation_ids and not any(f"[{cid}]" in summary for cid in citation_ids):
                summary = summary.rstrip() + " " + "".join(f"[{cid}]" for cid in citation_ids)
            notes: dict[str, str] = {}
            sources: dict[str, str] = {}
            for track in tracks:
                note = str(notes_raw.get(track["id"]) or "").strip()[:80]
                if not note:
                    note = fallback["track_notes"].get(track["id"], "")
                    sources[track["id"]] = "fallback"
                else:
                    sources[track["id"]] = "llm"
                notes[track["id"]] = note
            for track in tracks:
                track["note_source"] = sources.get(track["id"], "fallback")
            return {
                "ok": True,
                "source": f"llm:{response.raw_model or response.model}",
                "title": title,
                "summary": summary,
                "citation_ids": citation_ids,
                "track_notes": notes,
                "note_sources": sources,
            }
        except (LLMError, ValueError, json.JSONDecodeError):
            for track in tracks:
                track["note_source"] = "template"
            return {"ok": False, "source": "template-composer", **fallback}

    def _metrics(self, started: int, plan_response, provider: str, fallback: bool, plan_version: str) -> dict:
        usage = getattr(plan_response, "usage", {}) if plan_response else {}
        return {
            "total_ms": now_ms() - started,
            "provider": provider,
            "model": (getattr(plan_response, "raw_model", "") or getattr(self.llm, "last_model", "") or self.settings.model) if provider != "mock" else "rule-fallback",
            "plan_fallback": fallback,
            "plan_prompt_version": plan_version,
            "usage": usage,
            "llm_calls": 0 if provider == "mock" else (1 if plan_response else 0),
        }

    @staticmethod
    def _result(kind: str, payload: dict) -> dict:
        return {"ok": kind in {"playlist", "clarify", "refusal"}, "kind": kind, **payload}

    # ---------------- 知识问答 ----------------
    def ask(self, question: str, k: int = 4) -> dict:
        started = now_ms()
        if is_out_of_scope(question):
            return {
                "ok": True, "kind": "refusal",
                "answer": "这个问题超出音乐知识问答的范围。我可以回答情绪/能量、场景歌单、多样性排序和曲库引用规则相关的问题。",
                "citations": [], "hits": [], "sufficient": False,
                "agent_trace": [{"step": "guardrail", "tool": "scope_check", "status": "blocked", "ms": 0, "detail": "医疗/版权/隐私等越界请求"}],
                "metrics": {"total_ms": now_ms() - started, "provider": getattr(self.llm, "provider", "unknown"), "model": "", "llm_calls": 0, "usage": {}},
            }
        result = self.rag.answer(question, k=k)
        trace = list(result.get("trace", []))
        metrics = {
            "total_ms": result.get("latency_ms", now_ms() - started),
            "provider": result.get("provider", ""),
            "model": result.get("model", ""),
            "llm_calls": 0 if result.get("skipped_llm") else 1,
            "usage": result.get("usage", {}),
            "prompt_version": result.get("prompt_version", "v2"),
        }
        payload = {
            "ok": True,
            "kind": "answer" if result["sufficient"] else "insufficient",
            "answer": result["answer"],
            "citations": result["citations"],
            "citation_details": result.get("citation_details", result.get("hits", [])),
            "hits": result.get("hits", []),
            "sufficient": result["sufficient"],
            "citation_valid": result["citation_valid"],
            "fallback_direct": False,
            "mode": "rag",
            "agent_trace": trace,
            "metrics": metrics,
            "_debug_context": result.get("context", ""),
            "_debug_messages": result.get("messages", []),
        }

        # 知识库没有回答（无命中或模型判定 insufficient）时，允许再调用一次 API
        # 直接回答；结果会明确标记为 direct_api_fallback，且不伪造知识库引用。
        # 医疗/隐私/系统提示等越界输入已在上方 guardrail 拦截，不会走到这里。
        if (
            not result.get("sufficient")
            and self.settings.ask_api_fallback
            and not isinstance(self.llm, MockLLM)
        ):
            direct = self.rag.answer_direct(question)
            direct_answer = str(direct.get("answer") or "").strip()
            failed = direct_answer.startswith(("模型调用失败", "模型没有返回"))
            trace.append({
                "step": "direct_api_fallback",
                "tool": "llm_direct",
                "status": "ok" if direct_answer and not failed else "failed",
                "ms": direct.get("latency_ms", 0),
                "detail": (
                    f"{direct.get('model') or direct.get('provider') or ''}；"
                    f"知识库未回答，直接调用模型，无知识库引用"
                ),
            })
            payload["agent_trace"] = trace
            if direct_answer and not failed:
                close_usage = result.get("usage") or {}
                direct_usage = direct.get("usage") or {}
                merged_usage = dict(direct_usage)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    merged_usage[key] = int(close_usage.get(key, 0) or 0) + int(direct_usage.get(key, 0) or 0)
                payload.update({
                    "kind": "answer" if direct.get("sufficient", True) else "insufficient",
                    "answer": direct_answer,
                    "citations": [],
                    "citation_details": [],
                    "hits": [],
                    "sufficient": bool(direct.get("sufficient", True)),
                    "citation_valid": True,
                    "fallback_direct": True,
                    "mode": "direct_api_fallback",
                    "fallback_reason": "knowledge_not_answered",
                    "knowledge_sufficient": bool(result.get("sufficient")),
                    "knowledge_answer": result.get("answer", ""),
                    "knowledge_citations": result.get("citations", []),
                    "knowledge_hits": result.get("hits", []),
                    "metrics": {
                        "total_ms": metrics["total_ms"] + direct.get("latency_ms", 0),
                        "provider": direct.get("provider", ""),
                        "model": direct.get("model", ""),
                        "llm_calls": metrics["llm_calls"] + 1,
                        "usage": merged_usage,
                        "prompt_version": direct.get("prompt_version", "direct-v1"),
                        "fallback_direct": True,
                    },
                    "_debug_context": "",
                    "_debug_messages": direct.get("messages", []),
                })
        return payload


def clean_filters(raw: dict | None) -> dict:
    raw = raw or {}
    return {
        "moods": raw.get("moods") if isinstance(raw.get("moods"), list) else [],
        "scenes": raw.get("scenes") if isinstance(raw.get("scenes"), list) else [],
        "genres": raw.get("genres") if isinstance(raw.get("genres"), list) else [],
        "lang": str(raw.get("lang") or "any"),
        "energy": safe_int(raw.get("energy"), 50),
        "energy_set": bool(raw.get("energy_set", False)),
        "count": safe_int(raw.get("count"), 8),
        "variation": safe_float(raw.get("variation"), 0.0),
    }


def build_kb_query(plan: dict) -> str:
    bits = []
    bits.extend(plan.get("moods", [])[:3])
    bits.extend(plan.get("scenes", [])[:3])
    bits.extend(plan.get("genres", [])[:2])
    bits.extend(plan.get("keywords", [])[:3])
    if plan.get("energy") is not None:
        bits.append("能量")
    if plan.get("tempo"):
        bits.append("BPM")
    if not bits:
        bits.extend(plan.get("keywords", [])[:4])
    return " ".join(dict.fromkeys(bits))[:80]


def deterministic_compose(plan: dict, tracks: list[dict], citations: list[dict]) -> dict:
    tags = []
    tags.extend(plan.get("moods", [])[:2])
    tags.extend(plan.get("scenes", [])[:2])
    label = " · ".join(dict.fromkeys(tags)) or "此刻"
    title = f"{label}歌单"[:18]
    avg_match = round(sum(t["match"] for t in tracks) / max(1, len(tracks)), 1)
    citation_ids = [c["id"] for c in citations[:1]]
    cite = f"[{citation_ids[0]}]" if citation_ids else ""
    summary = (
        f"根据“{label}”和能量目标 {round(plan.get('energy', 50))}，从 24 首虚构曲库中筛出 "
        f"{len(tracks)} 首，平均匹配度 {avg_match}%。"
        f"排序同时限制同一歌手最多 2 首，避免音色重复。{cite}"
    )
    notes = {}
    for track in tracks:
        reason = "；".join((track.get("reasons") or [])[:2])
        notes[track["id"]] = f"{reason}；能量 {track['energy']}，{track['tempo']} BPM。"[:80]
    return {
        "title": title,
        "summary": summary[:400],
        "citation_ids": citation_ids,
        "track_notes": notes,
        "note_sources": {t["id"]: "fallback" for t in tracks},
    }


def _looks_like_question(text: str) -> bool:
    return bool(re.search(r"[？?]|为什么|怎么|如何|是什么|哪些|多少|区别|原理|吗$", text or ""))
