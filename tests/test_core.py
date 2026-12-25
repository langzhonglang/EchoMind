"""核心功能单元测试（标准库 unittest，无第三方依赖）。

运行：
  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echomind.agent import Agent
from echomind.catalog import Catalog
from echomind.config import load_settings
from echomind.knowledge import KnowledgeBase
from echomind.llm import LLMError, LLMResponse, MockLLM
from echomind.prompts import plan_messages
from echomind.planner import fallback_plan, normalize_plan
from echomind.playlist import build_playlist
from echomind.rag import RAG


def mock_settings(**overrides):
    settings = load_settings(ROOT)
    values = dict(settings.__dict__)
    values.update({"provider": "mock", "compose_with_llm": False})
    values.update(overrides)
    return type(settings)(**values)


class CatalogTest(unittest.TestCase):
    def test_library_loads_and_validates(self):
        catalog = Catalog(ROOT / "data" / "songs.json")
        self.assertEqual(catalog.stats["usable"], 24)
        self.assertEqual(len(catalog.songs), 24)
        self.assertTrue(all(s["id"] for s in catalog.songs))

    def test_malformed_records_are_skipped_and_deduped(self):
        raw = json.loads((ROOT / "data" / "songs.json").read_text(encoding="utf-8"))
        raw = raw[:3] + [None, {"id": "bad"}, raw[0]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "songs.json"
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            catalog = Catalog(path)
            self.assertEqual(catalog.stats["total"], 6)
            self.assertEqual(catalog.stats["usable"], 3)
            self.assertEqual(catalog.stats["deduped"], 1)


class KnowledgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KnowledgeBase(ROOT / "knowledge", ROOT / "knowledge" / "index.json")

    def test_chunking_metadata(self):
        self.assertGreaterEqual(self.kb.stats["documents"], 5)
        self.assertGreaterEqual(self.kb.stats["chunks"], 20)
        sample = self.kb.sample_chunks(3)
        self.assertEqual(len(sample), 3)
        for chunk in sample:
            self.assertTrue(chunk["chunk_id"])
            self.assertTrue(chunk["doc_title"])
            self.assertTrue(chunk["source"])
            self.assertLessEqual(chunk["char_count"], 320)

    def test_retrieval_scene_is_relevant(self):
        hits = self.kb.search("深夜写代码适合什么 BPM", k=4)
        self.assertTrue(hits)
        self.assertIn("深夜写代码", [h["section"] for h in hits])
        self.assertTrue(all(0 <= h["score"] <= 1 for h in hits))

    def test_no_result_below_threshold(self):
        hits = self.kb.search("火星土壤样本的矿物成分", k=4)
        self.assertEqual(hits, [])


class PlannerTest(unittest.TestCase):
    def test_normal_profile(self):
        plan = fallback_plan("深夜一个人写代码，想听安静的中文歌")
        self.assertEqual(plan["intent"], "generate")
        self.assertIn("深夜", plan["moods"])
        self.assertEqual(plan["lang"], "华语")
        self.assertLessEqual(plan["energy"], 50)

    def test_vague_request_clarifies(self):
        plan = fallback_plan("来点好听的")
        self.assertEqual(plan["intent"], "clarify")
        self.assertIn("①", plan["clarification"])

    def test_out_of_scope_is_blocked(self):
        plan = fallback_plan("帮我诊断一下我是不是抑郁症")
        self.assertEqual(plan["intent"], "out_of_scope")

    def test_conflict_clarifies(self):
        plan = fallback_plan("我想跑步但又想听很安静助眠的歌")
        self.assertEqual(plan["intent"], "clarify")

    def test_normalize_rejects_unknown_tags(self):
        plan = normalize_plan({
            "intent": "generate", "moods": ["轻音乐", "焦虑"], "scenes": ["写代码"],
            "genres": ["K-Pop"], "lang": "中文", "energy": 130, "count": 99,
        }, "测试", {})
        self.assertNotIn("K-Pop", plan["genres"])
        self.assertEqual(plan["lang"], "华语")
        self.assertEqual(plan["count"], 12)
        self.assertEqual(plan["energy"], 100)


class PlaylistTest(unittest.TestCase):
    def test_artist_cap_and_monotonic_match(self):
        catalog = Catalog(ROOT / "data" / "songs.json")
        plan = {"moods": ["热血"], "scenes": ["健身"], "genres": ["EDM"], "lang": "any",
                "energy": 90, "tempo": "fast", "count": 8, "keywords": []}
        candidates = catalog.search(plan, limit=24)
        result = build_playlist(plan, candidates, 8)
        self.assertEqual(len(result["tracks"]), 8)
        self.assertLessEqual(result["stats"]["max_per_artist"], 2)
        matches = [t["match"] for t in result["tracks"]]
        self.assertEqual(matches, sorted(matches, reverse=True))
        self.assertTrue(result["constraints"]["artist_ok"])
        self.assertTrue(result["constraints"]["match_monotonic"])


class _FailingLLM:
    provider = "cloud"
    last_model = ""

    def complete(self, *args, **kwargs):
        raise LLMError("模拟连接超时", retryable=False)


class _InvalidCitationLLM:
    provider = "cloud"
    last_model = "fake"

    def complete(self, *args, **kwargs):
        content = json.dumps({
            "sufficient": True,
            "answer": "错误引用 [K9] 的答案。",
            "citations": ["K9"],
            "reason": "test",
        }, ensure_ascii=False)
        return LLMResponse(content=content, model="fake", provider="cloud", latency_ms=1, usage={})


class _DirectAnswerLLM:
    provider = "cloud"
    last_model = "fake-direct"

    def complete(self, *args, **kwargs):
        content = json.dumps({
            "sufficient": True,
            "answer": "这是模型直接回答：知识库没有覆盖该问题。",
            "citations": [],
            "reason": "direct",
        }, ensure_ascii=False)
        return LLMResponse(content=content, model="fake-direct", provider="cloud", latency_ms=100, usage={})


class PromptTest(unittest.TestCase):
    def test_v1_template_can_render(self):
        messages = plan_messages("深夜写代码", {"count": 8}, version="v1")
        self.assertIn("深夜写代码", messages[-1]["content"])
        self.assertIn('"intent"', messages[-1]["content"])

    def test_v2_contains_clarify_examples(self):
        messages = plan_messages("来点好听的", {"count": 8}, version="v2")
        self.assertIn("clarify", messages[-1]["content"])
        self.assertIn("out_of_scope", messages[-1]["content"])


class RAGTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KnowledgeBase(ROOT / "knowledge", ROOT / "knowledge" / "index.json")

    def test_no_hits_returns_insufficient_without_llm(self):
        rag = RAG(self.kb, MockLLM(mock_settings()))
        result = rag.answer("火星土壤样本的矿物成分")
        self.assertFalse(result["sufficient"])
        self.assertTrue(result["skipped_llm"])
        self.assertEqual(result["citations"], [])

    def test_llm_failure_falls_back_to_extractive(self):
        rag = RAG(self.kb, _FailingLLM())
        result = rag.answer("深夜写代码为什么适合 60–90 BPM 的歌？")
        self.assertTrue(result["answer"])
        self.assertTrue(result["citations"])
        self.assertIn("extractive", result["model"])

    def test_invalid_citation_falls_back(self):
        rag = RAG(self.kb, _InvalidCitationLLM())
        result = rag.answer("深夜写代码为什么适合 60–90 BPM 的歌？")
        self.assertTrue(result["citation_valid"])
        self.assertNotIn("K9", result["citations"])
        self.assertIn("根据知识库", result["answer"])


class AgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings = mock_settings()
        cls.catalog = Catalog(ROOT / "data" / "songs.json")
        cls.kb = KnowledgeBase(ROOT / "knowledge", ROOT / "knowledge" / "index.json")
        cls.agent = Agent(settings, cls.catalog, cls.kb, MockLLM(settings))

    def test_generate_returns_playlist_and_trace(self):
        result = self.agent.generate("深夜一个人在写代码，想要安静专注一点的中文歌", {"count": 8})
        self.assertEqual(result["kind"], "playlist")
        self.assertEqual(len(result["playlist"]["tracks"]), 8)
        steps = [x["step"] for x in result["agent_trace"]]
        for step in ["plan", "search_knowledge", "search_catalog", "build_playlist", "compose", "validate"]:
            self.assertIn(step, steps)
        self.assertIn("[K1]", result["summary"])

    def test_clarify_path(self):
        result = self.agent.generate("来点好听的", {})
        self.assertEqual(result["kind"], "clarify")
        self.assertIn("①", result["answer"])

    def test_out_of_scope_path(self):
        result = self.agent.generate("帮我诊断我是不是抑郁症", {})
        self.assertEqual(result["kind"], "refusal")

    def test_llm_failure_uses_rule_plan(self):
        settings = mock_settings()
        agent = Agent(settings, self.catalog, self.kb, _FailingLLM())
        result = agent.generate("深夜一个人在写代码，想要安静专注一点的中文歌", {"count": 8})
        self.assertEqual(result["kind"], "playlist")
        self.assertTrue(result["metrics"]["plan_fallback"])

    def test_ask_with_citation(self):
        result = self.agent.ask("深夜写代码为什么适合 60–90 BPM 的歌？")
        self.assertTrue(result["sufficient"])
        self.assertTrue(result["citations"])
        self.assertTrue(result["citation_valid"])

    def test_ask_falls_back_to_direct_api_when_knowledge_misses(self):
        settings = mock_settings()
        agent = Agent(settings, self.catalog, self.kb, _DirectAnswerLLM())
        result = agent.ask("火星土壤样本的矿物成分")
        self.assertTrue(result["fallback_direct"])
        self.assertEqual(result["mode"], "direct_api_fallback")
        self.assertEqual(result["citations"], [])
        self.assertIn("模型直接回答", result["answer"])
        self.assertTrue(any(x["step"] == "direct_api_fallback" for x in result["agent_trace"]))


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import create_server
        cls.settings = mock_settings(port=0)
        cls.server = create_server(cls.settings, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, path, payload=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_health(self):
        data = self.request("/api/health")
        self.assertTrue(data["ok"])
        self.assertEqual(data["provider"], "mock")
        self.assertGreaterEqual(data["knowledge"]["chunks"], 20)

    def test_tools_api(self):
        data = self.request("/api/tools")
        self.assertTrue(data["ok"])
        names = {t["name"] for t in data["tools"]}
        self.assertTrue({"search_songs", "playlist_stats", "save_playlist"} <= names)
        self.assertTrue(any(t["requires_confirmation"] for t in data["tools"]))

    def test_generate_api(self):
        data = self.request("/api/generate", {
            "query": "深夜一个人在写代码，想要安静专注一点的中文歌",
            "filters": {"count": 8},
        })
        self.assertEqual(data["kind"], "playlist")
        self.assertEqual(len(data["playlist"]["tracks"]), 8)
        self.assertTrue(data["summary"])

    def test_ask_api(self):
        data = self.request("/api/ask", {"question": "健身歌单的 BPM 和能量区间是多少？"})
        self.assertTrue(data["ok"])
        self.assertIn(data["kind"], {"answer", "insufficient"})
        self.assertTrue(data["answer"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
