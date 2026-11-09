#!/usr/bin/env python3
"""实验6 · 运行单 Agent Harness。

示例：
  python lab6/run_agent.py --scenario normal --provider cloud
  python lab6/run_agent.py --scenario save --confirm approve
  python lab6/run_agent.py --scenario save --confirm reject

正常流程会真实调用云端模型和工具；--provider mock 只用于离线检查。
"""
from __future__ import annotations

import argparse
import json
import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.catalog import Catalog
from echomind.config import Settings, load_settings
from echomind.harness import AgentHarness, HarnessConfig
from echomind.llm import build_llm
from echomind.tools import ToolRegistry

NORMAL_GOAL = (
    "为「深夜写代码」生成 6 首歌单：先调用 search_songs 找到候选，"
    "再调用 playlist_stats 统计这 6 首歌的能量、BPM 和歌手数，"
    "最后在 final.song_ids 中给出选中的 6 首。不要保存。"
)
SAVE_GOAL = (
    "为「深夜写代码」生成 6 首歌单：先 search_songs、再 playlist_stats，"
    "然后调用 save_playlist 保存为《深夜专注》，最后给出 final.song_ids。"
)


def build_settings(provider: str, total_timeout: float, max_steps: int) -> Settings:
    base = load_settings(ROOT)
    values = dict(base.__dict__)
    values.update({
        "provider": provider,
        "timeout": 60.0,
        "max_tokens": 900,
        "agent_total_timeout": total_timeout,
        "agent_max_steps": max_steps,
        "agent_max_tool_calls": max(2, max_steps + 1),
    })
    return Settings(**values)


def confirm_cli(request: dict, timeout: float = 20.0) -> str:
    preview = request.get("preview", {})
    print("\n" + "=" * 64)
    print("[需要人工确认] 写操作")
    print("工具：", request.get("tool"))
    print("摘要：", preview.get("summary", ""))
    print("影响：", preview.get("impact", ""))
    print(f"参数：{json.dumps(request.get('arguments', {}), ensure_ascii=False)}")
    print(f"请在 {timeout:g} 秒内输入 y 同意 / n 拒绝；超时按拒绝处理。")
    result: queue.Queue = queue.Queue()

    def read():
        try:
            result.put(input("确认执行? [y/N] ").strip().lower())
        except EOFError:
            result.put("")

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    try:
        answer = result.get(timeout=timeout)
    except queue.Empty:
        print("\n等待超时，按拒绝处理。")
        return "timeout"
    return "approved" if answer in {"y", "yes", "同意"} else "rejected"


def print_trace(result: dict) -> None:
    print("\n" + "=" * 64)
    print(f"run_id: {result.get('run_id')}")
    print(f"status: {result.get('status')}    steps={result.get('steps')} tools={result.get('tool_calls')}")
    print(f"reason: {result.get('reason')}")
    for item in result.get("trace", []):
        step = item.get("step")
        event = item.get("event")
        status = item.get("status")
        tool = item.get("tool", "")
        detail = item.get("detail") or ""
        duration = item.get("duration_ms")
        if event == "model":
            print(f"[{step}] model  {status} {duration}ms  usage={item.get('usage')}")
        elif event == "tool":
            print(f"[{step}] tool   {tool}  {status} {duration}ms  {json.dumps(item.get('arguments', {}), ensure_ascii=False)}")
            print(f"       result {json.dumps(item.get('result', {}), ensure_ascii=False)[:500]}")
        elif event == "final_check":
            print(f"[{step}] check  {status}  {detail}")
        elif event == "confirmation":
            print(f"[{step}] confirm {status}  {detail}")
        else:
            print(f"[{step}] {event} {status} {detail}")
    print("final:", json.dumps(result.get("final"), ensure_ascii=False))
    print("log:", result.get("run_id") and str(ROOT / "logs" / "agent_runs.jsonl"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["normal", "save"], default="normal")
    parser.add_argument("--provider", choices=["cloud", "mock"], default="cloud")
    parser.add_argument("--confirm", choices=["approve", "reject", "ask"], default="reject")
    parser.add_argument("--max-steps", type=int, default=6)
    parser.add_argument("--total-timeout", type=float, default=240.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    settings = build_settings(args.provider, args.total_timeout, args.max_steps)
    catalog = Catalog(settings.catalog_path)
    tools = ToolRegistry(catalog, settings.saved_playlists_path)
    llm = build_llm(settings)
    config = HarnessConfig(
        max_steps=args.max_steps,
        max_tool_calls=max(2, args.max_steps + 1),
        total_timeout=args.total_timeout,
        llm_timeout=settings.agent_llm_timeout,
        tool_timeout=settings.agent_tool_timeout,
        confirm_timeout=settings.agent_confirm_timeout,
        native_tools=args.provider != "mock",
    )
    harness = AgentHarness(llm, tools, config, log_dir=settings.log_dir, run_dir=settings.agent_run_dir)
    goal = NORMAL_GOAL if args.scenario == "normal" else SAVE_GOAL
    if args.confirm == "ask":
        confirm = confirm_cli
    elif args.confirm == "approve":
        confirm = lambda request: "approved"
    else:
        confirm = lambda request: "rejected"

    result = harness.run(goal, confirm=confirm, metadata={"scenario": args.scenario, "provider": args.provider})
    print_trace(result)
    if args.out:
        out = ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("saved:", out)
    return 0 if result.get("status") == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
