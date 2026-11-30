"""实验8端到端任务用例：启动 mock 服务，走真实 HTTP 接口。

覆盖：正常问答、正常歌单、空输入任务失败、非法任务类型、重复提交、
取消、会话列表、失败重试、刷新后读取。真实云端由实验7/5的记录负责；
这里用 mock provider 保证 8 个用例可重复、不依赖公共接口。
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_server
from echomind.config import load_settings

OUT = ROOT / "lab8" / "outputs"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8799"


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def wait_task(task_id: str, timeout: float = 15.0) -> dict:
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        status, data = call("GET", "/api/tasks/" + task_id)
        last = data.get("task") or {}
        if last.get("status") in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.08)
    return last


def main() -> int:
    settings = replace(load_settings(), provider="mock", host="127.0.0.1", port=8799)
    server = create_server(settings, settings.host, settings.port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.8)
    results = []

    # E1 正常问答
    status, data = call("POST", "/api/tasks", {
        "kind": "ask", "input": {"question": "健身歌单的 BPM 和能量区间是多少？"},
        "session_id": "s-e2e", "request_id": "r-ask",
    })
    t1 = data.get("task", {})
    done = wait_task(t1.get("task_id", ""))
    results.append({"id": "E1", "case": "正常问答", "http": status, "status": done.get("status"),
                    "answer": (done.get("result") or {}).get("answer", ""), "task_id": t1.get("task_id")})

    # E2 正常歌单
    status, data = call("POST", "/api/tasks", {
        "kind": "generate", "input": {"query": "深夜写代码，安静的中文歌", "filters": {}},
        "session_id": "s-e2e", "request_id": "r-gen",
    })
    t2 = data.get("task", {})
    done = wait_task(t2.get("task_id", ""))
    tracks = (((done.get("result") or {}).get("playlist") or {}).get("tracks") or [])
    results.append({"id": "E2", "case": "正常歌单", "http": status, "status": done.get("status"),
                    "tracks": len(tracks), "task_id": t2.get("task_id")})

    # E3 空问题：任务接受后失败，错误可读
    status, data = call("POST", "/api/tasks", {
        "kind": "ask", "input": {"question": ""}, "session_id": "s-e2e", "request_id": "r-empty",
    })
    t3 = data.get("task", {})
    done = wait_task(t3.get("task_id", ""))
    results.append({"id": "E3", "case": "空输入任务失败", "http": status, "status": done.get("status"),
                    "error": done.get("error"), "task_id": t3.get("task_id")})

    # E4 非法任务类型由后端拒绝
    status, data = call("POST", "/api/tasks", {
        "kind": "shell", "input": {"command": "dir"}, "session_id": "s-e2e",
    })
    results.append({"id": "E4", "case": "非法任务类型", "http": status,
                    "error": data.get("error", {}).get("code")})

    # E5 重复 request_id 返回同一任务
    status, data = call("POST", "/api/tasks", {
        "kind": "ask", "input": {"question": "健身歌单的 BPM 和能量区间是多少？"},
        "session_id": "s-e2e", "request_id": "r-ask",
    })
    results.append({"id": "E5", "case": "重复提交", "http": status,
                    "same_task": data.get("task", {}).get("task_id") == t1.get("task_id"),
                    "reused": data.get("task", {}).get("reused", False)})

    # E6 取消请求（mock 很快，记录取消是否被接受及最终状态；真正取消运行中任务见单元测试）
    status, data = call("POST", "/api/tasks", {
        "kind": "ask", "input": {"question": "知识库更新流程是什么？"}, "session_id": "s-e2e",
    })
    t6 = data.get("task", {})
    status2, cdata = call("POST", f"/api/tasks/{t6.get('task_id')}/cancel")
    done = wait_task(t6.get("task_id", ""))
    results.append({"id": "E6", "case": "取消请求", "http": status, "cancel_http": status2,
                    "cancel_requested": cdata.get("task", {}).get("cancel_requested"),
                    "status": done.get("status"), "task_id": t6.get("task_id")})

    # E7 会话列表
    status, data = call("GET", "/api/tasks?session_id=s-e2e")
    results.append({"id": "E7", "case": "会话任务列表", "http": status,
                    "count": len(data.get("tasks", []))})

    # E8 失败重试
    status, data = call("POST", f"/api/tasks/{t3.get('task_id')}/retry",
                        {"input": {"question": "知识库更新流程是什么？"}})
    retry = data.get("task", {})
    done = wait_task(retry.get("task_id", ""))
    results.append({"id": "E8", "case": "失败重试", "http": status,
                    "new_task": retry.get("task_id") != t3.get("task_id"),
                    "status": done.get("status"), "task_id": retry.get("task_id")})

    # E9 刷新后按 task_id 读取（服务端持久化）
    status, data = call("GET", "/api/tasks/" + (t2.get("task_id") or ""))
    results.append({"id": "E9", "case": "刷新后读取任务", "http": status,
                    "status": data.get("task", {}).get("status")})

    (OUT / "e2e.json").write_text(json.dumps({"base": BASE, "provider": "mock", "results": results},
                                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"{r['id']} {r['case']} http={r.get('http')} status={r.get('status')}" for r in results]
    (OUT / "e2e.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    server.shutdown()
    server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
