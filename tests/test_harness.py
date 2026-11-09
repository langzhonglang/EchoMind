"""实验6 · 工具与 Harness 测试（标准库 unittest）。"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.catalog import Catalog
from echomind.harness import AgentHarness, HarnessConfig
from echomind.llm import LLMResponse
from echomind.tools import ToolRegistry


class ScriptedLLM:
    provider = "scripted"
    last_model = "scripted-1"

    def __init__(self, actions):
        self.actions = list(actions)
        self.i = 0
        self.calls = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        action = self.actions[min(self.i, len(self.actions) - 1)]
        self.i += 1
        content = action if isinstance(action, str) else json.dumps(action, ensure_ascii=False)
        return LLMResponse(content=content, model="scripted", provider="scripted", latency_ms=1)


class SlowLLM:
    provider = "scripted"
    last_model = "slow"

    def complete(self, messages, **kwargs):
        time.sleep(0.5)
        return LLMResponse(content='{"action":"final","answer":"too late"}', model="slow", provider="scripted", latency_ms=500)


class HarnessFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.catalog = Catalog(ROOT / "data" / "songs.json")
        self.playlists = self.root / "saved_playlists.json"
        self.tools = ToolRegistry(self.catalog, self.playlists, search_timeout=0.4, stats_timeout=0.4, save_timeout=0.4)
        self.ids = ["s01", "s14", "s07", "s21", "s15", "s12"]

    def tearDown(self):
        self.tmp.cleanup()

    def harness(self, actions, **config):
        cfg_values = {"max_steps": 8, "max_tool_calls": 8}
        cfg_values.update(config)
        cfg = HarnessConfig(**cfg_values)
        return AgentHarness(ScriptedLLM(actions), self.tools, cfg,
                            log_dir=self.root / "logs", run_dir=self.root / "runs")


class ToolTest(HarnessFixture):
    def test_search_valid(self):
        result = self.tools.call("search_songs", {"moods": ["深夜"], "limit": 6})
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["count"], 6)
        self.assertTrue(all(s["id"].startswith("s") for s in result["result"]["songs"]))

    def test_search_bad_limit_is_rejected_before_execution(self):
        result = self.tools.call("search_songs", {"limit": 99})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "out_of_range")

    def test_search_unknown_tag_is_rejected(self):
        result = self.tools.call("search_songs", {"moods": ["不存在的情绪"]})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "invalid_arguments")

    def test_unknown_tool_is_rejected(self):
        result = self.tools.call("os_system", {"cmd": "dir"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "unknown_tool")

    def test_stats_unknown_song(self):
        result = self.tools.call("playlist_stats", {"song_ids": ["s01", "s99"]})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "unknown_song")

    def test_save_is_idempotent_and_conflict_is_detected(self):
        first = self.tools.call("save_playlist", {"title": "测试歌单", "song_ids": self.ids})
        self.assertTrue(first["ok"])
        second = self.tools.call("save_playlist", {"title": "测试歌单", "song_ids": self.ids})
        self.assertTrue(second["ok"])
        self.assertTrue(second["result"]["existing"])
        conflict = self.tools.call("save_playlist", {"title": "测试歌单", "song_ids": self.ids[:5]})
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["error"]["code"], "conflict")

    def test_tool_timeout_stops_waiting(self):
        self.tools.specs["search_songs"].handler = lambda args: time.sleep(1.0) or {}
        self.tools.specs["search_songs"].timeout = 0.1
        result = self.tools.call("search_songs", {})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "tool_timeout")
        self.assertFalse(result["cancelled"])
        self.assertTrue(result["timed_out"])


class HarnessTest(HarnessFixture):
    def actions_normal(self):
        return [
            {"action": "tool", "tool": "search_songs", "arguments": {"moods": ["深夜", "专注"], "limit": 6}},
            {"action": "tool", "tool": "playlist_stats", "arguments": {"song_ids": self.ids}},
            {"action": "final", "answer": "已选出 6 首适合深夜专注的歌，并完成统计。", "song_ids": self.ids},
        ]

    def test_normal_completion_and_log(self):
        result = self.harness(self.actions_normal()).run("为深夜写代码生成 6 首歌单并统计")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["steps"], 3)
        self.assertEqual(result["tool_calls"], 2)
        self.assertEqual(result["final"]["song_ids"], self.ids)
        self.assertTrue((self.root / "runs" / (result["run_id"] + ".json")).exists())
        self.assertTrue((self.root / "logs" / "agent_runs.jsonl").exists())

    def test_bad_arguments_are_fed_back_and_corrected(self):
        actions = [
            {"action": "tool", "tool": "search_songs", "arguments": {"limit": 99}},
            *self.actions_normal(),
        ]
        result = self.harness(actions).run("为深夜写代码生成 6 首歌单并统计")
        self.assertEqual(result["status"], "completed")
        errors = [t for t in result["trace"] if t.get("event") == "tool_validate" and t.get("status") == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("out_of_range", errors[0]["detail"])

    def test_tool_exception_is_captured(self):
        self.tools.specs["search_songs"].handler = lambda args: (_ for _ in ()).throw(RuntimeError("模拟工具崩溃"))
        result = self.harness([{"action": "tool", "tool": "search_songs", "arguments": {}}]).run("找一个歌单")
        self.assertEqual(result["status"], "failed")
        tool_events = [t for t in result["trace"] if t.get("event") == "tool"]
        self.assertEqual(tool_events[0]["status"], "error")
        self.assertIn("tool_exception", json.dumps(tool_events[0], ensure_ascii=False))

    def test_step_limit_is_enforced(self):
        result = self.harness([{"action": "tool", "tool": "search_songs", "arguments": {}}], max_steps=1) \
            .run("为深夜写代码生成 6 首歌单并统计")
        self.assertEqual(result["status"], "step_limit")
        self.assertEqual(result["steps"], 1)

    def test_total_timeout_is_enforced(self):
        h = AgentHarness(SlowLLM(), self.tools, HarnessConfig(total_timeout=5, llm_timeout=5),
                         log_dir=self.root / "logs", run_dir=self.root / "runs")
        h.config.total_timeout = 0.1
        result = h.run("为深夜写代码生成 6 首歌单")
        self.assertEqual(result["status"], "timeout")

    def test_confirmation_approved_writes_playlist(self):
        actions = [
            {"action": "tool", "tool": "search_songs", "arguments": {"moods": ["深夜", "专注"], "limit": 6}},
            {"action": "tool", "tool": "playlist_stats", "arguments": {"song_ids": self.ids}},
            {"action": "tool", "tool": "save_playlist", "arguments": {"title": "深夜专注", "song_ids": self.ids}},
            {"action": "final", "answer": "已保存 6 首歌到《深夜专注》。", "song_ids": self.ids},
        ]
        seen = {}

        def confirm(request):
            seen.update(request)
            return True

        result = self.harness(actions).run("为深夜写代码生成 6 首歌单并保存", confirm=confirm)
        self.assertEqual(result["status"], "completed")
        self.assertTrue(self.playlists.exists())
        self.assertIn("save_playlist", [t.get("tool") for t in result["trace"] if t.get("event") == "tool"])
        self.assertTrue(seen["preview"]["impact"])

    def test_confirmation_rejected_does_not_write(self):
        actions = [
            {"action": "tool", "tool": "search_songs", "arguments": {"moods": ["深夜", "专注"], "limit": 6}},
            {"action": "tool", "tool": "playlist_stats", "arguments": {"song_ids": self.ids}},
            {"action": "tool", "tool": "save_playlist", "arguments": {"title": "深夜专注", "song_ids": self.ids}},
            {"action": "final", "answer": "用户拒绝保存，未写入文件。", "song_ids": self.ids},
        ]
        result = self.harness(actions).run("为深夜写代码生成 6 首歌单并保存", confirm=lambda request: False)
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["final"]["save_skipped"])
        self.assertFalse(self.playlists.exists())
        denied = [t for t in result["trace"] if t.get("event") == "confirmation"]
        self.assertEqual(denied[0]["status"], "rejected")

    def test_secret_is_redacted_in_run_log(self):
        result = self.harness(self.actions_normal()).run(
            "为深夜写代码生成 6 首歌单并统计",
            metadata={"api_key": "sk-secret-123", "nested": {"token": "abc"}},
        )
        text = (self.root / "runs" / (result["run_id"] + ".json")).read_text(encoding="utf-8")
        self.assertNotIn("sk-secret-123", text)
        self.assertNotIn('"abc"', text)
        self.assertIn("***", text)

    def test_cancel_between_steps(self):
        h = self.harness([])
        self.assertFalse(h.cancel("run-not-exist"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
