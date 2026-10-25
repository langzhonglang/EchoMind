#!/usr/bin/env python3
"""重建知识库索引并打印抽查信息。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.knowledge import KnowledgeBase


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", type=int, default=5)
    args = parser.parse_args()
    kb = KnowledgeBase(ROOT / "knowledge", ROOT / "knowledge" / "index.json")
    kb.reload(rebuild=True)
    print(json.dumps(kb.stats, ensure_ascii=False, indent=2))
    for chunk in kb.sample_chunks(args.show):
        print("-" * 72)
        print(chunk["chunk_id"], "|", chunk["doc_title"], "|", chunk["section"], "|", chunk["char_count"], "字")
        print(chunk["text"][:220])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
