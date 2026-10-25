#!/usr/bin/env python3
"""连接失败/超时降级实测：把 base_url 指向一个不可达端口。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.agent import Agent
from echomind.catalog import Catalog
from echomind.config import Settings, load_settings
from echomind.knowledge import KnowledgeBase
from echomind.llm import build_llm
from echomind.rag import RAG


def main() -> int:
    base = load_settings(ROOT)
    values = dict(base.__dict__)
    values.update({
        "provider": "cloud",
        "base_url": "http://127.0.0.1:9/v1/chat/completions",
        "timeout": 1.5,
        "max_tokens": 400,
        "compose_with_llm": False,
        "log_prompts": True,
    })
    settings = Settings(**values)
    catalog = Catalog(settings.catalog_path)
    kb = KnowledgeBase(settings.knowledge_dir, settings.knowledge_index_path)
    llm = build_llm(settings)
    agent = Agent(settings, catalog, kb, llm)
    rag = RAG(kb, llm)

    started = time.time()
    gen = agent.generate("深夜写代码，想听安静的中文歌", {"count": 8})
    gen_elapsed = int((time.time() - started) * 1000)
    started = time.time()
    ask = rag.answer("深夜写代码为什么适合 60–90 BPM 的歌？")
    ask_elapsed = int((time.time() - started) * 1000)

    output = {
        "base_url": settings.base_url,
        "timeout_seconds": settings.timeout,
        "generate": {
            "elapsed_ms": gen_elapsed,
            "kind": gen.get("kind"),
            "plan_fallback": gen.get("metrics", {}).get("plan_fallback"),
            "track_count": len(gen.get("playlist", {}).get("tracks", [])),
            "trace": gen.get("agent_trace", []),
        },
        "ask": {
            "elapsed_ms": ask_elapsed,
            "sufficient": ask.get("sufficient"),
            "model": ask.get("model"),
            "answer": ask.get("answer", ""),
            "citations": ask.get("citations", []),
        },
    }
    out = ROOT / "lab5" / "outputs" / "failure_test.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
