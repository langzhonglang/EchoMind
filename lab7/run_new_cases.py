"""为实验7补跑新增的 2 个样例（Q9/Q10）的直接模型与 RAG 结果。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.config import load_settings
from echomind.knowledge import KnowledgeBase
from echomind.llm import build_llm
from echomind.rag import RAG


def main() -> int:
    settings = load_settings()
    settings = settings.__class__(**{**settings.__dict__, "provider": "cloud"})
    kb = KnowledgeBase(settings.knowledge_dir, settings.knowledge_index_path)
    llm = build_llm(settings)
    rag = RAG(kb, llm)
    testset = json.loads((ROOT / "lab7" / "testset.json").read_text(encoding="utf-8"))
    wanted = {x["id"]: x for x in testset if x["id"] in {"Q9", "Q10"}}
    out = []
    for cid, case in wanted.items():
        row = {"id": cid, "type": case["type"], "question": case["question"],
               "points": case["points"], "no_answer": case["no_answer"]}
        for name, fn in (("direct", rag.answer_direct), ("rag", rag.answer)):
            result = fn(case["question"])
            row[name] = result
            print(name, cid, result.get("latency_ms"), (result.get("answer") or "")[:80], flush=True)
            time.sleep(2)
        out.append(row)
    path = ROOT / "lab7" / "outputs" / "new_cases.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("saved", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
