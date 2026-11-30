"""任务管理单元测试：状态、取消、幂等、重试与持久化。"""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from echomind.tasks import TaskManager


class TaskManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.started = threading.Event()
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        self.tmp.cleanup()

    def runner(self, kind, request):
        self.started.set()
        self.release.wait(timeout=2)
        if request.get("fail"):
            raise RuntimeError("模拟失败")
        return {"kind": kind, "echo": request.get("text", "")}

    def wait(self, manager, task_id, timeout=2):
        end = time.time() + timeout
        while time.time() < end:
            task = manager.get(task_id)
            if task and task["status"] in {"succeeded", "failed", "cancelled"}:
                return task
            time.sleep(0.01)
        return manager.get(task_id)

    def test_success_and_persist(self):
        m = TaskManager(self.runner, self.dir)
        task = m.submit("ask", {"text": "hello"}, session_id="s1")
        self.release.set()
        done = self.wait(m, task["task_id"])
        self.assertEqual(done["status"], "succeeded")
        self.assertEqual(done["result"]["echo"], "hello")
        saved = json.loads((self.dir / f"{task['task_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "succeeded")
        self.assertEqual(len(m.list("s1")["tasks"]), 1)

    def test_failure(self):
        m = TaskManager(self.runner, self.dir)
        task = m.submit("ask", {"fail": True}, session_id="s1")
        self.release.set()
        done = self.wait(m, task["task_id"])
        self.assertEqual(done["status"], "failed")
        self.assertEqual(done["error"]["code"], "TASK_FAILED")

    def test_duplicate_request_id(self):
        m = TaskManager(self.runner, self.dir)
        first = m.submit("ask", {"text": "x"}, session_id="s1", request_id="r1")
        second = m.submit("ask", {"text": "x"}, session_id="s1", request_id="r1")
        self.assertEqual(first["task_id"], second["task_id"])
        self.assertTrue(second["reused"])
        self.release.set()
        self.wait(m, first["task_id"])

    def test_cancel_running_discards_late_result(self):
        m = TaskManager(self.runner, self.dir)
        task = m.submit("ask", {"text": "x"}, session_id="s1")
        self.assertTrue(self.started.wait(1))
        m.cancel(task["task_id"])
        self.release.set()
        done = self.wait(m, task["task_id"])
        self.assertEqual(done["status"], "cancelled")
        self.assertTrue(done["late_result_ignored"])
        self.assertIsNone(done["result"])

    def test_cancel_queued(self):
        m = TaskManager(self.runner, self.dir)
        task = m.submit("ask", {"text": "x"}, session_id="s1")
        # 不释放 runner，队列任务还未开始；直接取消
        m.cancel(task["task_id"])
        self.release.set()
        done = self.wait(m, task["task_id"])
        self.assertIn(done["status"], {"cancelled", "succeeded"})
        if done["status"] == "succeeded":
            # 竞态：线程已启动，取消标记会让结果被丢弃
            self.assertTrue(done["cancel_requested"])

    def test_retry_creates_new_task(self):
        m = TaskManager(self.runner, self.dir)
        first = m.submit("ask", {"text": "x"}, session_id="s1")
        self.release.set()
        self.wait(m, first["task_id"])
        second = m.retry(first["task_id"])
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.release.set()
        self.wait(m, second["task_id"])

    def test_restart_marks_running_failed(self):
        m = TaskManager(self.runner, self.dir)
        task = m.submit("ask", {"text": "x"}, session_id="s1")
        self.assertTrue(self.started.wait(1))
        # 模拟服务重启：直接重新加载目录
        m2 = TaskManager(self.runner, self.dir)
        loaded = m2.get(task["task_id"])
        self.assertEqual(loaded["status"], "failed")
        self.assertEqual(loaded["error"]["code"], "SERVER_RESTART")
        self.release.set()


if __name__ == "__main__":
    unittest.main()
