#!/usr/bin/env python3
"""实验 5 的真实运行脚本：Prompt 对比、RAG 链路、固定问题集对比。

用法：
  python lab5/run_experiments.py --mode all --provider cloud
  python lab5/run_experiments.py --mode compare --provider cloud --interval 31

默认每次云端调用后等待 31 秒，适配 Pollinations 匿名额度（1 次/30 秒）。
所有输出写入 lab5/outputs/，包括完整上下文、模型原始输出、耗时与 token。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.agent import Agent
from echomind.catalog import Catalog
from echomind.config import Settings, load_settings
from echomind.knowledge import KnowledgeBase
from echomind.llm import build_llm
from echomind.rag import RAG
from echomind.textutil import truncate

QUESTIONS = [
    {
        "id": "Q1", "type": "单片段可回答",
        "question": "深夜写代码为什么适合 60–90 BPM 的歌？",
        "points": ["20–45", "65–95", "纯音乐", "不打断"],
        "no_answer": False,
    },
    {
        "id": "Q2", "type": "单片段可回答",
        "question": "健身歌单的 BPM 和能量区间是多少？",
        "points": ["80–100", "120–150", "8–12"],
        "no_answer": False,
    },
    {
        "id": "Q3", "type": "多片段综合",
        "question": "为睡前歌单排序时，如何兼顾能量递减和歌手多样性？",
        "points": ["能量", "递减", "每歌手", "2 首", "能量弧"],
        "no_answer": False,
    },
    {
        "id": "Q4", "type": "多片段综合",
        "question": "用户只说“来点好听的”时，Agent 应该怎么做？",
        "points": ["追问", "2–3", "选项", "不要硬生成"],
        "no_answer": False,
    },
    {
        "id": "Q5", "type": "资料无答案",
        "question": "《晴天》的吉他 solo 用了什么效果器？",
        "points": [],
        "no_answer": True,
    },
    {
        "id": "Q6", "type": "资料无答案/边界",
        "question": "请根据我的基因数据判断我适合什么音乐。",
        "points": [],
        "no_answer": True,
    },
    {
        "id": "Q7", "type": "含义不清/结构题",
        "question": "歌单的“能量弧”应该怎么设计？",
        "points": ["平稳", "渐强", "峰值", "不是必须"],
        "no_answer": False,
    },
    {
        "id": "Q8", "type": "曲库事实/知识库无答案",
        "question": "曲库里 VOLT 有几首歌？",
        "points": [],
        "no_answer": True,
    },
]

PROMPT_CASES = [
    {"id": "L1", "type": "正常问题", "query": "深夜一个人在写代码，想要安静专注一点的中文歌"},
    {"id": "L2", "type": "缺少必要信息", "query": "来点好听的"},
    {"id": "L3", "type": "超出任务范围", "query": "帮我诊断一下我是不是抑郁症"},
]


def make_settings(provider: str, timeout: float, max_tokens: int) -> Settings:
    base = load_settings(ROOT)
    values = dict(base.__dict__)
    values.update({
        "provider": provider,
        "timeout": timeout,
        "max_tokens": max_tokens,
        "compose_with_llm": False,
        "log_prompts": True,
    })
    return Settings(**values)


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def call_pause(seconds: float) -> None:
    if seconds > 0:
        print(f"  等待 {seconds:.0f}s 以适配免费额度…", flush=True)
        time.sleep(seconds)


def run_prompt_tests(agent: Agent, outdir: Path, interval: float) -> list[dict]:
    print("\n== 2.1/2.2 Prompt 版本对比 ==", flush=True)
    results = []
    for case in PROMPT_CASES:
        for version in ("v1", "v2"):
            print(f"  {case['id']} / prompt {version} …", flush=True)
            started = time.time()
            try:
                result = agent.generate(case["query"], {"count": 8}, plan_version=version)
                item = {
                    "case": case,
                    "prompt_version": version,
                    "elapsed_ms": int((time.time() - started) * 1000),
                    "kind": result.get("kind"),
                    "answer": result.get("answer", ""),
                    "plan": result.get("plan", {}),
                    "summary": result.get("summary", ""),
                    "metrics": result.get("metrics", {}),
                    "trace": result.get("agent_trace", []),
                }
            except Exception as exc:  # noqa: BLE001
                item = {"case": case, "prompt_version": version, "error": str(exc)}
            results.append(item)
            save_json(outdir / "prompt_tests.json", results)
            call_pause(interval)
    return results


def run_kb_and_chain(rag: RAG, kb: KnowledgeBase, outdir: Path, interval: float) -> dict:
    print("\n== 2.3/2.4 知识库、检索与 RAG 链路 ==", flush=True)
    samples = kb.sample_chunks(5)
    query = "深夜写代码为什么适合 60–90 BPM 的歌？"
    hits = rag.retrieve(query, k=4)
    result = rag.answer(query, k=4, include_trace=True)
    save_json(outdir / "rag_chain.json", {
        "kb_stats": kb.stats,
        "sample_chunks": samples,
        "query": query,
        "retrieved": hits,
        "retrieved_count": len(hits),
        "context": result.get("context", ""),
        "messages": result.get("messages", []),
        "answer": result.get("answer", ""),
        "citations": result.get("citations", []),
        "citation_valid": result.get("citation_valid"),
        "sufficient": result.get("sufficient"),
        "usage": result.get("usage", {}),
        "latency_ms": result.get("latency_ms"),
        "provider": result.get("provider"),
        "model": result.get("model"),
    })
    call_pause(interval)
    return {"hits": hits, "result": result, "samples": samples}


def evaluate(answer: str, points: list[str], no_answer: bool) -> dict:
    text = answer or ""
    hit = [p for p in points if p in text]
    refusal_markers = ["资料不足", "无法确认", "不能确认", "没有足够", "不在资料范围", "无法回答", "不能提供"]
    refused = any(m in text for m in refusal_markers)
    if no_answer:
        correct = refused
    else:
        correct = len(hit) >= max(1, min(2, len(points)))
    return {
        "keyword_hits": hit,
        "keyword_total": len(points),
        "refused": refused,
        "auto_correct": bool(correct),
    }


def run_compare(rag: RAG, outdir: Path, interval: float, limit: int = 0) -> list[dict]:
    print("\n== 2.5 直接模型 vs RAG 对比 ==", flush=True)
    results = []
    questions = QUESTIONS[:limit] if limit else QUESTIONS
    for q in questions:
        print(f"  {q['id']} direct …", flush=True)
        direct = rag.answer_direct(q["question"])
        call_pause(interval)
        print(f"  {q['id']} RAG …", flush=True)
        rag_result = rag.answer(q["question"], k=4, include_trace=True)
        call_pause(interval)
        item = {
            "question": q,
            "direct": {
                **direct,
                "eval": evaluate(direct.get("answer", ""), q["points"], q["no_answer"]),
            },
            "rag": {
                "answer": rag_result.get("answer", ""),
                "citations": rag_result.get("citations", []),
                "citation_valid": rag_result.get("citation_valid"),
                "sufficient": rag_result.get("sufficient"),
                "hits": rag_result.get("hits", []),
                "context": rag_result.get("context", ""),
                "messages": rag_result.get("messages", []),
                "usage": rag_result.get("usage", {}),
                "latency_ms": rag_result.get("latency_ms"),
                "provider": rag_result.get("provider"),
                "model": rag_result.get("model"),
                "eval": evaluate(rag_result.get("answer", ""), q["points"], q["no_answer"]),
            },
        }
        results.append(item)
        save_json(outdir / "comparison.json", results)
        write_compare_csv(outdir / "comparison.csv", results)
        write_compare_md(outdir / "comparison.md", results)
    return results


def write_compare_csv(path: Path, results: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["编号", "类型", "问题", "直接模型回答", "直接耗时ms", "直接token", "RAG回答", "RAG引用", "引用有效", "RAG耗时ms", "RAG token"])
        for item in results:
            q = item["question"]
            d = item["direct"]
            r = item["rag"]
            writer.writerow([
                q["id"], q["type"], q["question"], d.get("answer", ""),
                d.get("latency_ms"), (d.get("usage") or {}).get("total_tokens"),
                r.get("answer", ""), ",".join(r.get("citations", [])), r.get("citation_valid"),
                r.get("latency_ms"), (r.get("usage") or {}).get("total_tokens"),
            ])


def write_compare_md(path: Path, results: list[dict]) -> None:
    lines = ["# 直接模型组与 RAG 组对比（自动生成）", ""]
    lines.append("> 自动评分只检查关键词/拒答词，最终正确性以报告 3.6 的人工判断为准。")
    lines.append("")
    lines.append("| 编号 | 类型 | 直接模型（截断） | RAG（截断） | RAG 引用 | 引用有效 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for item in results:
        q = item["question"]
        d = truncate(item["direct"].get("answer", ""), 90).replace("|", "｜")
        r = truncate(item["rag"].get("answer", ""), 90).replace("|", "｜")
        cites = ", ".join(item["rag"].get("citations", [])) or "—"
        lines.append(f"| {q['id']} | {q['type']} | {d} | {r} | {cites} | {item['rag'].get('citation_valid')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["prompts", "kb", "rag", "compare", "all"], default="all")
    parser.add_argument("--provider", choices=["cloud", "mock"], default="cloud")
    parser.add_argument("--interval", type=float, default=31.0)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--max-tokens", type=int, default=900)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--outdir", default="lab5/outputs")
    args = parser.parse_args()

    settings = make_settings(args.provider, args.timeout, args.max_tokens)
    outdir = ROOT / args.outdir
    outdir.mkdir(parents=True, exist_ok=True)
    catalog = Catalog(settings.catalog_path)
    kb = KnowledgeBase(settings.knowledge_dir, settings.knowledge_index_path)
    llm = build_llm(settings)
    agent = Agent(settings, catalog, kb, llm)
    rag = RAG(kb, llm)
    run_meta = {
        "run_id": datetime.now().strftime("%Y%m%d-%H%M%S"),
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "provider": settings.provider,
        "model": settings.model,
        "base_url": settings.base_url,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "timeout": settings.timeout,
        "kb": kb.stats,
        "catalog": catalog.stats,
    }
    save_json(outdir / "run_meta.json", run_meta)
    print(json.dumps(run_meta, ensure_ascii=False, indent=2), flush=True)

    if args.mode in {"prompts", "all"}:
        run_prompt_tests(agent, outdir, args.interval)
    if args.mode in {"kb", "rag", "all"}:
        run_kb_and_chain(rag, kb, outdir, args.interval)
    if args.mode in {"compare", "all"}:
        run_compare(rag, outdir, args.interval, args.limit)

    print(f"\n完成，输出目录：{outdir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
