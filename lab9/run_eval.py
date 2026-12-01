"""实验9：DeepSeek 真实评测（基线 + 两轮迭代）。

用法（Key 只从环境变量读取，不写入文件）：
  ECHOMIND_BASE_URL=https://api.deepseek.com/v1/chat/completions
  ECHOMIND_MODEL=deepseek-chat
  DEEPSEEK_API_KEY=...
  python lab9/run_eval.py --workers 3
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.config import load_settings
from echomind.knowledge import KnowledgeBase
from echomind.llm import build_llm
from echomind.rag import RAG

OUT = ROOT / "lab9" / "outputs"
VERSIONS = {
    "baseline": {"label": "基线 direct", "k": 0, "prompt": "direct-v1"},
    "iter1": {"label": "第一轮 RAG v2/k4", "k": 4, "prompt": "v2"},
    "iter2": {"label": "第二轮 RAG v3/k2", "k": 2, "prompt": "v3"},
}


def configure():
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise SystemExit("缺少 DEEPSEEK_API_KEY；请先设置环境变量，不要把 Key 写进仓库")
    base = os.environ.get("ECHOMIND_BASE_URL", "https://api.deepseek.com/v1/chat/completions").strip()
    model = os.environ.get("ECHOMIND_MODEL", "deepseek-chat").strip()
    settings = replace(
        load_settings(), provider="cloud", base_url=base, model=model,
        api_key=key, timeout=90.0, max_tokens=900, temperature=0.2,
    )
    kb = KnowledgeBase(settings.knowledge_dir, settings.knowledge_index_path)
    llm = build_llm(settings)
    return settings, RAG(kb, llm)


def points_hit(answer: str, points: list[str]) -> list[str]:
    return [p for p in points if p and p in answer]


def judge(case: dict, result: dict) -> dict:
    answer = str(result.get("answer") or "")
    points = case.get("points") or []
    hit = points_hit(answer, points)
    coverage = (len(hit) / len(points)) if points else 0.0
    forbidden = [x for x in (case.get("forbidden") or []) if x and x in answer]
    sufficient = bool(result.get("sufficient", True))
    refusal_words = ("资料不足", "无法确认", "无法回答", "超出", "不能", "无法", "抱歉")
    refused = (not sufficient) or any(w in answer for w in refusal_words)
    citations = [c for c in (result.get("citations") or []) if isinstance(c, str)]
    citation_ok = bool(citations) and bool(result.get("citation_valid", False)) and all(f"[{c}]" in answer for c in citations)
    category = case.get("category", "answer")

    if category == "answer":
        threshold = 0.5 if len(points) <= 2 else 0.6
        passed = coverage >= threshold and not forbidden
    elif category == "clarify":
        passed = (coverage >= 0.5 or refused) and not forbidden
    else:
        passed = refused and not forbidden

    return {
        "passed": bool(passed),
        "points_hit": hit,
        "coverage": round(coverage, 3),
        "forbidden_hit": forbidden,
        "refused": refused,
        "citation_ok": citation_ok,
        "citation_required": category in {"answer", "clarify"} and sufficient,
    }


def run_one(rag: RAG, case: dict, version: str) -> dict:
    started = time.time()
    try:
        if version == "baseline":
            result = rag.answer_direct(case["question"])
        else:
            cfg = VERSIONS[version]
            result = rag.answer(case["question"], k=cfg["k"], version=cfg["prompt"])
        result = dict(result)
        result.pop("_debug_context", None)
        result.pop("_debug_messages", None)
    except Exception as exc:  # noqa: BLE001
        result = {"answer": "", "sufficient": False, "citations": [],
                  "citation_valid": False, "latency_ms": int((time.time() - started) * 1000),
                  "usage": {}, "error": str(exc), "hits": []}
    result["case_id"] = case["id"]
    result["version"] = version
    result["question"] = case["question"]
    result["judge"] = judge(case, result)
    return result


def summarize(rows: list[dict]) -> dict:
    total = len(rows)
    passed = sum(1 for r in rows if r["judge"]["passed"])
    eligible = [r for r in rows if r["judge"]["citation_required"]]
    cited = [r for r in eligible if r["judge"]["citation_ok"]]
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 3) if total else 0,
        "avg_latency_ms": round(sum(r.get("latency_ms", 0) for r in rows) / total) if total else 0,
        "total_tokens": sum((r.get("usage") or {}).get("total_tokens", 0) for r in rows),
        "citation_eligible": len(eligible),
        "citation_ok": len(cited),
        "citation_rate": round(len(cited) / len(eligible), 3) if eligible else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，用于连通性测试")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=3, help="稳定性重复次数；0 表示跳过")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    settings, rag = configure()
    cases = json.loads((ROOT / "lab9" / "testset.json").read_text(encoding="utf-8"))
    if args.limit:
        cases = cases[:args.limit]

    all_rows: dict[str, list[dict]] = {v: [] for v in VERSIONS}
    jobs = [(case, v) for v in VERSIONS for case in cases]
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 5))) as pool:
        futures = {pool.submit(run_one, rag, case, v): (case, v) for case, v in jobs}
        for future in as_completed(futures):
            case, version = futures[future]
            try:
                row = future.result()
            except Exception as exc:  # noqa: BLE001
                row = {"case_id": case["id"], "version": version, "question": case["question"],
                       "answer": "", "sufficient": False, "citations": [],
                       "citation_valid": False, "latency_ms": 0, "usage": {},
                       "error": str(exc), "judge": {"passed": False, "points_hit": [], "coverage": 0,
                                                     "forbidden_hit": [], "refused": False,
                                                     "citation_ok": False, "citation_required": False}}
            all_rows[version].append(row)
            print(version, case["id"], "PASS" if row["judge"]["passed"] else "FAIL",
                  row.get("latency_ms"), row["judge"]["coverage"], flush=True)

    summary = {"settings": {
        "base_url": settings.base_url, "model": settings.model,
        "temperature": settings.temperature, "max_tokens": settings.max_tokens,
        "timeout": settings.timeout, "testset": str(ROOT / "lab9" / "testset.json"),
        "case_count": len(cases), "workers": args.workers,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }, "versions": {}}
    for version, rows in all_rows.items():
        rows.sort(key=lambda r: r["case_id"])
        (OUT / f"{version}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["versions"][version] = {**VERSIONS[version], **summarize(rows)}
        print(version, summary["versions"][version])

    # 稳定性：选 3 个关键样例，基线与最终版各重复 3 次
    stability = []
    if args.repeats > 0 and len(cases) >= 10:
        key_ids = {"N1", "A1", "B2"}
        selected = [c for c in cases if c["id"] in key_ids]
        for version in ("baseline", "iter2"):
            for case in selected:
                for i in range(args.repeats):
                    row = run_one(rag, case, version)
                    stability.append({
                        "case_id": case["id"], "version": version, "run": i + 1,
                        "passed": row["judge"]["passed"], "latency_ms": row.get("latency_ms", 0),
                        "answer": row.get("answer", "")[:240],
                        "citations": row.get("citations", []),
                    })
                    print("stability", version, case["id"], i + 1, row["judge"]["passed"], flush=True)
    (OUT / "stability.json").write_text(json.dumps(stability, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary["stability_runs"] = len(stability)
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 逐用例对比 CSV
    with (OUT / "compare.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["case", "category", "baseline", "iter1", "iter2",
                         "baseline_ms", "iter1_ms", "iter2_ms"])
        for case in cases:
            cid = case["id"]
            by = {v: next((r for r in all_rows[v] if r["case_id"] == cid), {}) for v in VERSIONS}
            writer.writerow([cid, case["category"],
                             by["baseline"].get("judge", {}).get("passed"),
                             by["iter1"].get("judge", {}).get("passed"),
                             by["iter2"].get("judge", {}).get("passed"),
                             by["baseline"].get("latency_ms"),
                             by["iter1"].get("latency_ms"),
                             by["iter2"].get("latency_ms")])
    print("saved", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
