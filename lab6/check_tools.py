#!/usr/bin/env python3
"""直接测试工具的正确参数与错误参数（接入 Agent 之前）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.catalog import Catalog
from echomind.tools import ToolRegistry


def main() -> int:
    catalog = Catalog(ROOT / "data" / "songs.json")
    tools = ToolRegistry(catalog, ROOT / "data" / "saved_playlists.json")
    checks = [
        {"name": "search_songs", "args": {"moods": ["深夜", "专注"], "limit": 6}, "note": "正确参数"},
        {"name": "search_songs", "args": {"limit": 99}, "note": "错误参数：limit 越界"},
        {"name": "playlist_stats", "args": {"song_ids": ["s01", "s14"]}, "note": "正确参数"},
        {"name": "playlist_stats", "args": {"song_ids": ["s01", "s999"]}, "note": "错误参数：未知歌曲"},
        {"name": "os_system", "args": {"cmd": "dir"}, "note": "错误参数：未注册工具"},
    ]
    out = []
    for check in checks:
        result = tools.call(check["name"], check["args"])
        item = {"note": check["note"], "tool": check["name"], "args": check["args"], "result": result}
        out.append(item)
        print(json.dumps(item, ensure_ascii=False, indent=2))
    output = ROOT / "lab6" / "outputs" / "tool_checks.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("saved:", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
