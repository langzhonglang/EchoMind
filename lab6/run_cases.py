#!/usr/bin/env python3
"""实验6 · 生成 5 类测试的可复现证据。

normal 使用真实云端运行结果（lab6/outputs/real_normal.json）；
参数错误、工具异常、步数限制、人工确认使用脚本化模型触发边界，
不把模拟结果写成真实模型行为。
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.catalog import Catalog
from echomind.harness import AgentHarness, HarnessConfig
from echomind.llm import LLMResponse
from echomind.tools import ToolRegistry

OUT = ROOT / "lab6" / "outputs" / "cases"


class ScriptedLLM:
    provider = "scripted"
    last_model = "scripted-case"

    def __init__(self, actions):
        self.actions = list(actions)
        self.i = 0

    def complete(self, messages, **kwargs):
        action = self.actions[min(self.i, len(self.actions) - 1)]
        self.i += 1
        return LLMResponse(content=json.dumps(action, ensure_ascii=False), model="scripted", provider="scripted", latency_ms=1)


def build_tools(path):
    catalog = Catalog(ROOT / "data" / "songs.json")
    return ToolRegistry(catalog, path)


def run(name, goal, actions, *, config=None, confirm=None, tools=None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tools = tools or build_tools(root / "saved.json")
        harness = AgentHarness(
            ScriptedLLM(actions), tools,
            config or HarnessConfig(max_steps=8, max_tool_calls=8),
            log_dir=root / "logs", run_dir=root / "runs",
        )
        result = harness.run(goal, confirm=confirm, metadata={"case": name})
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / (name + ".json")
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(name, "->", result["status"], "steps", result["steps"], "tools", result["tool_calls"], "reason", result["reason"][:120])
        return result


def main() -> int:
    ids = ["s01", "s14", "s07", "s21", "s15", "s12"]
    normal = [
        {"action": "tool", "tool": "search_songs", "arguments": {"moods": ["深夜", "专注"], "limit": 6}},
        {"action": "tool", "tool": "playlist_stats", "arguments": {"song_ids": ids}},
        {"action": "final", "answer": "已选出 6 首适合深夜专注的歌并完成统计。", "song_ids": ids},
    ]
    # 1) 参数错误：先给非法 limit，程序校验后反馈，模型修正
    param = run("param_error", "为深夜写代码生成 6 首歌单并统计", [
        {"action": "tool", "tool": "search_songs", "arguments": {"limit": 99}},
        *normal,
    ])

    # 2) 工具异常：注入一个会抛异常的 search 工具
    with tempfile.TemporaryDirectory() as tmp:
        tools = build_tools(Path(tmp) / "saved.json")
        tools.specs["search_songs"].handler = lambda args: (_ for _ in ()).throw(RuntimeError("模拟工具崩溃"))
        crashed = run("tool_exception", "为深夜写代码生成 6 首歌单", [
            {"action": "tool", "tool": "search_songs", "arguments": {}},
        ], tools=tools, config=HarnessConfig(max_steps=4, max_tool_calls=3))

    # 3) 步数限制
    limited = run("step_limit", "为深夜写代码生成 6 首歌单并统计", [
        {"action": "tool", "tool": "search_songs", "arguments": {"limit": 6}},
    ], config=HarnessConfig(max_steps=1, max_tool_calls=2))

    # 4) 人工确认：同意
    save_actions = [
        {"action": "tool", "tool": "search_songs", "arguments": {"moods": ["深夜", "专注"], "limit": 6}},
        {"action": "tool", "tool": "playlist_stats", "arguments": {"song_ids": ids}},
        {"action": "tool", "tool": "save_playlist", "arguments": {"title": "深夜专注", "song_ids": ids}},
        {"action": "final", "answer": "已保存 6 首歌到《深夜专注》。", "song_ids": ids},
    ]
    approve = run("confirm_approve", "为深夜写代码生成 6 首歌单并保存", save_actions,
                  confirm=lambda request: True)
    reject_actions = save_actions[:3] + [{"action": "final", "answer": "用户拒绝保存，未写入文件。", "song_ids": ids}]
    reject = run("confirm_reject", "为深夜写代码生成 6 首歌单并保存", reject_actions,
                 confirm=lambda request: False)

    summary = {
        "normal": json.loads((ROOT / "lab6" / "outputs" / "real_normal.json").read_text(encoding="utf-8"))
        if (ROOT / "lab6" / "outputs" / "real_normal.json").exists() else {"status": "missing"},
        "param_error": param,
        "tool_exception": crashed,
        "step_limit": limited,
        "confirm_approve": approve,
        "confirm_reject": reject,
    }
    summary_path = ROOT / "lab6" / "outputs" / "case_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("saved", summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


