"""异步任务管理：任务编号、状态、取消、重试、持久化。

模型调用本身不能强制终止；cancel() 只设置取消标记，正在等待的调用结束后
结果会被丢弃，并把任务标记为 cancelled。这样界面和日志都不会把迟到结果
当成当前结果。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

TERMINAL = {"succeeded", "failed", "cancelled"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


@dataclass
class Task:
    task_id: str
    session_id: str
    kind: str
    request: dict
    status: str = "queued"
    created_at: str = field(default_factory=_now)
    started_at: str = ""
    finished_at: str = ""
    result: dict | None = None
    error: dict | None = None
    cancel_requested: bool = False
    late_result_ignored: bool = False
    request_id: str = ""

    def view(self, include_result: bool = True) -> dict:
        payload = {
            "task_id": self.task_id,
            "session_id": self.session_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "cancel_requested": self.cancel_requested,
            "late_result_ignored": self.late_result_ignored,
        }
        if include_result:
            payload["result"] = self.result
            payload["error"] = self.error
        return payload


class TaskManager:
    def __init__(self, runner: Callable[[str, dict], dict], task_dir: Path):
        self.runner = runner
        self.task_dir = Path(task_dir)
        self.task_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: dict[str, Task] = {}
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._load()

    def _path(self, task_id: str) -> Path:
        return self.task_dir / f"{task_id}.json"

    def _persist(self, task: Task) -> None:
        self._path(task.task_id).write_text(
            json.dumps(task.view(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def _load(self) -> None:
        for path in sorted(self.task_dir.glob("task-*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                task = Task(
                    task_id=data["task_id"], session_id=data.get("session_id", "session-legacy"),
                    kind=data.get("kind", "unknown"), request=data.get("request") or {},
                    status=data.get("status", "failed"), created_at=data.get("created_at", ""),
                    started_at=data.get("started_at", ""), finished_at=data.get("finished_at", ""),
                    result=data.get("result"), error=data.get("error"),
                    cancel_requested=bool(data.get("cancel_requested")),
                    late_result_ignored=bool(data.get("late_result_ignored")),
                    request_id=data.get("request_id", ""),
                )
                if task.status in {"queued", "running"}:
                    task.status = "failed"
                    task.error = {"code": "SERVER_RESTART", "message": "服务重启，任务未完成，请重试"}
                    task.finished_at = _now()
                    self._persist(task)
                self._tasks[task.task_id] = task
            except (OSError, ValueError, KeyError):
                continue

    def submit(self, kind: str, request: dict, *, session_id: str = "",
               request_id: str = "") -> dict:
        if kind not in {"generate", "ask", "agent"}:
            raise ValueError("kind 必须是 generate / ask / agent")
        if not isinstance(request, dict):
            raise ValueError("request 必须是对象")
        session_id = (session_id or "").strip() or f"session-{uuid.uuid4().hex[:10]}"
        with self._lock:
            if request_id:
                for task in self._tasks.values():
                    if task.session_id == session_id and task.request_id == request_id:
                        data = task.view()
                        data["reused"] = True
                        return data
            task_id = "task-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
            task = Task(task_id=task_id, session_id=session_id, kind=kind,
                        request=request, request_id=request_id)
            self._tasks[task_id] = task
            self._events[task_id] = threading.Event()
            self._persist(task)
            threading.Thread(target=self._run, args=(task_id,), daemon=True).start()
            return task.view()

    def _run(self, task_id: str) -> None:
        with self._lock:
            task = self._tasks[task_id]
            event = self._events[task_id]
            if event.is_set():
                task.status = "cancelled"
                task.finished_at = _now()
                self._persist(task)
                return
            task.status = "running"
            task.started_at = _now()
            self._persist(task)
        try:
            result = self.runner(task.kind, task.request)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                if event.is_set():
                    task.status = "cancelled"
                    task.late_result_ignored = True
                else:
                    task.status = "failed"
                    task.error = {"code": "TASK_FAILED", "message": str(exc)[:300]}
                task.finished_at = _now()
                self._persist(task)
            return
        with self._lock:
            if event.is_set():
                task.status = "cancelled"
                task.late_result_ignored = True
            else:
                task.status = "succeeded"
                task.result = result
            task.finished_at = _now()
            self._persist(task)

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return task.view() if task else None

    def list(self, session_id: str = "") -> dict:
        with self._lock:
            rows = [t.view(include_result=False) for t in self._tasks.values()
                    if not session_id or t.session_id == session_id]
            rows.sort(key=lambda x: x["created_at"], reverse=True)
            return {"ok": True, "tasks": rows[:50]}

    def cancel(self, task_id: str) -> dict | None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return None
            if task.status in TERMINAL:
                return task.view()
            self._events[task_id].set()
            task.cancel_requested = True
            if task.status == "queued":
                task.status = "cancelled"
                task.finished_at = _now()
            # running: 不把状态假装成已停止，等模型返回后丢弃结果
            self._persist(task)
            return task.view()

    def retry(self, task_id: str, request: dict | None = None) -> dict | None:
        with self._lock:
            old = self._tasks.get(task_id)
            if old is None:
                return None
            payload = dict(old.request)
            if isinstance(request, dict):
                payload.update(request)
            return self.submit(old.kind, payload, session_id=old.session_id)
