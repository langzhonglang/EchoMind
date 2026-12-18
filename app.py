"""EchoMind HTTP 服务：静态前端 + /api 接口（标准库实现，无第三方依赖）。"""
from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import sys
import threading
import time
import traceback
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from echomind.agent import Agent
from echomind.catalog import Catalog
from echomind.config import Settings, load_settings
from echomind.harness import AgentHarness, HarnessConfig
from echomind.knowledge import KnowledgeBase
from echomind.llm import build_llm
from echomind.textutil import truncate
from echomind.tools import ToolRegistry
from echomind.security import InputTooLong, is_public_static, redact_sensitive, validate_task_input
from echomind.tasks import TaskManager


def configure_logging(settings: Settings) -> logging.Logger:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("echomind")
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(settings.log_dir / "app.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logger.addHandler(file_handler)
    logger.addHandler(console)
    return logger


class Service:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.logger = configure_logging(settings)
        self.catalog = Catalog(settings.catalog_path)
        self.kb = KnowledgeBase(settings.knowledge_dir, settings.knowledge_index_path)
        self.llm = build_llm(settings)
        self.agent = Agent(settings, self.catalog, self.kb, self.llm)
        self.tools = ToolRegistry(self.catalog, settings.saved_playlists_path)
        self.tasks = TaskManager(self._run_task, settings.log_dir / "tasks")
        self._lock = threading.Lock()
        self.logger.info(
            "EchoMind 启动 provider=%s model=%s catalog=%s chunks=%s",
            settings.provider, settings.model, self.catalog.stats, self.kb.stats,
        )

    def _run_task(self, kind: str, request: dict) -> dict:
        """任务线程的实际执行入口；所有参数在这里再次校验。"""
        validate_task_input(kind, request)
        if kind == "generate":
            query = str(request.get("query") or "").strip()
            if not query:
                raise ValueError("query 不能为空")
            filters = request.get("filters") if isinstance(request.get("filters"), dict) else {}
            version = str(request.get("plan_version") or "v2")
            return self.generate(query, filters, plan_version=version)
        if kind == "ask":
            question = str(request.get("question") or "").strip()
            if not question:
                raise ValueError("question 不能为空")
            return self.ask(question, k=max(1, min(int(request.get("k") or 4), 6)))
        if kind == "agent":
            goal = str(request.get("goal") or "").strip()
            if not goal:
                raise ValueError("goal 不能为空")
            max_steps = max(1, min(int(request.get("max_steps") or 6), 8))
            return self.run_agent(goal, max_steps=max_steps,
                                  confirm=str(request.get("confirm") or "reject"),
                                  success_criteria=request.get("success_criteria"))
        raise ValueError("未知任务类型：" + kind)

    def health(self) -> dict:
        data = self.agent.health()
        data["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        data["tools"] = [t["name"] for t in self.tools.schemas()]
        data["agent_defaults"] = {
            "max_steps": self.settings.agent_max_steps,
            "max_tool_calls": self.settings.agent_max_tool_calls,
            "total_timeout": self.settings.agent_total_timeout,
            "confirm_timeout": self.settings.agent_confirm_timeout,
        }
        return data

    def generate(self, query: str, filters: dict, plan_version: str = "v2") -> dict:
        with self._lock:
            return self.agent.generate(query, filters, plan_version=plan_version)

    def ask(self, question: str, k: int = 4) -> dict:
        with self._lock:
            result = self.agent.ask(question, k=k)
        result.pop("_debug_context", None)
        result.pop("_debug_messages", None)
        return result

    def knowledge(self) -> dict:
        return {
            "ok": True,
            "stats": self.kb.stats,
            "samples": self.kb.sample_chunks(5),
        }

    def songs(self) -> dict:
        return {"ok": True, "stats": self.catalog.stats, "songs": self.catalog.songs}

    def reload_knowledge(self) -> dict:
        self.kb.reload(rebuild=True)
        return {"ok": True, "stats": self.kb.stats}

    def tool_schemas(self) -> dict:
        return {"ok": True, "tools": self.tools.schemas()}

    def run_agent(self, goal: str, max_steps: int = 6, confirm: str = "reject",
                  success_criteria: dict | None = None) -> dict:
        """同步运行一次单 Agent Harness；confirm 是调用方显式给出的用户决定。"""
        with self._lock:
            config = HarnessConfig(
                max_steps=max_steps,
                max_tool_calls=max(2, min(8, max_steps + 1)),
                total_timeout=self.settings.agent_total_timeout,
                llm_timeout=self.settings.agent_llm_timeout,
                tool_timeout=self.settings.agent_tool_timeout,
                confirm_timeout=self.settings.agent_confirm_timeout,
                native_tools=self.settings.provider != "mock",
            )
            harness = AgentHarness(
                self.llm, self.tools, config,
                log_dir=self.settings.log_dir,
                run_dir=self.settings.agent_run_dir,
            )
            decision = "approve" if str(confirm).lower() in {"approve", "yes", "true", "1"} else "reject"
            return harness.run(goal, confirm=lambda request: decision,
                               success_criteria=success_criteria)


class RequestTooLarge(ValueError):
    """请求体超过限制，单独映射为 413。"""


class EchoMindHandler(BaseHTTPRequestHandler):
    server_version = "EchoMind/2.0"

    # 由 create_server 注入
    service: Service
    root: Path

    def log_message(self, fmt: str, *args) -> None:
        # 默认访问日志太吵，统一记录到 app.log
        if self.path.startswith("/api/"):
            self.service.logger.info("HTTP %s %s", self.command, self.path)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, code: str, message: str, request_id: str = "") -> None:
        self._send_json(status, {"ok": False, "error": {"code": code, "message": message}, "request_id": request_id})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > self.service.settings.request_body_limit:
            # 丢弃已声明请求体再返回 413，避免客户端在服务端关闭连接时看到连接中断。
            # 只读到 2MB 上限，防止恶意 Content-Length 拖住线程。
            remaining = min(length, 2 * 1024 * 1024)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            raise RequestTooLarge("请求体超过 64KB 限制")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是合法 JSON：" + str(exc)) from exc
        if not isinstance(value, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return value

    def do_OPTIONS(self) -> None:
        # 同源页面不需要 CORS；不再返回 Access-Control-Allow-Origin: *
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/health":
            self._send_json(200, self.service.health())
            return
        if path == "/api/knowledge":
            self._send_json(200, self.service.knowledge())
            return
        if path == "/api/songs":
            self._send_json(200, self.service.songs())
            return
        if path == "/api/tools":
            self._send_json(200, self.service.tool_schemas())
            return
        if path == "/api/tasks":
            session_id = parse_qs(parsed.query).get("session_id", [""])[0]
            self._send_json(200, self.service.tasks.list(session_id))
            return
        if path.startswith("/api/tasks/"):
            task_id = path[len("/api/tasks/"):].strip("/")
            task = self.service.tasks.get(task_id)
            if task is None:
                self._error(404, "TASK_NOT_FOUND", "任务不存在", uuid.uuid4().hex[:10])
            else:
                self._send_json(200, {"ok": True, "task": task})
            return
        if path == "/api/demo":
            self._send_json(200, {
                "ok": True,
                "presets": [
                    {"label": "深夜写代码", "text": "深夜一个人在写代码，想要安静专注一点的中文歌"},
                    {"label": "周末咖啡馆", "text": "周末下午在咖啡馆看书，想要慵懒治愈的"},
                    {"label": "跑步燃脂", "text": "跑步健身，要节奏感强、很燃的"},
                    {"label": "雨天 emo", "text": "下雨天有点emo，想听忧郁的慢歌"},
                    {"label": "公路旅行", "text": "自驾旅行在路上，想要元气好听的流行歌"},
                    {"label": "睡前助眠", "text": "准备睡觉了，要很安静的纯音乐"},
                ],
                "questions": [
                    "深夜写代码为什么适合 60–90 BPM 的歌？",
                    "健身歌单的 BPM 和能量区间是多少？",
                    "周杰伦的《夜曲》在曲库里是什么风格？",
                ],
            })
            return
        self._serve_static(path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        request_id = uuid.uuid4().hex[:10]
        started = time.time()
        try:
            body = self._read_json()
            if path == "/api/generate":
                query = str(body.get("query") or "").strip()
                if len(query) > 2000:
                    self._error(413, "QUERY_TOO_LONG", "描述不能超过 2000 字", request_id)
                    return
                filters = body.get("filters") if isinstance(body.get("filters"), dict) else {}
                version = str(body.get("plan_version") or "v2")
                result = self.service.generate(query, filters, plan_version=version)
                self._send_json(200, result)
            elif path == "/api/ask":
                question = str(body.get("question") or "").strip()
                if not question:
                    self._error(400, "EMPTY_QUESTION", "请输入问题", request_id)
                    return
                if len(question) > 1000:
                    self._error(413, "QUESTION_TOO_LONG", "问题不能超过 1000 字", request_id)
                    return
                try:
                    k = int(body.get("k") or 4)
                except (TypeError, ValueError):
                    k = 4
                result = self.service.ask(question, k=max(1, min(k, 6)))
                self._send_json(200, result)
            elif path == "/api/agent":
                goal = str(body.get("goal") or "").strip()
                if not goal:
                    self._error(400, "EMPTY_GOAL", "请输入 Agent 任务目标", request_id)
                    return
                if len(goal) > 1200:
                    self._error(413, "GOAL_TOO_LONG", "任务目标不能超过 1200 字", request_id)
                    return
                try:
                    max_steps = int(body.get("max_steps") or 6)
                except (TypeError, ValueError):
                    max_steps = 6
                confirm = str(body.get("confirm") or "reject")
                criteria = body.get("success_criteria") if isinstance(body.get("success_criteria"), dict) else None
                result = self.service.run_agent(goal, max_steps=max(1, min(max_steps, 8)),
                                                confirm=confirm, success_criteria=criteria)
                self._send_json(200, result)
            elif path == "/api/tasks":
                kind = str(body.get("kind") or "").strip()
                request = body.get("input") if isinstance(body.get("input"), dict) else {}
                if not request:
                    request = {k: v for k, v in body.items() if k not in {"kind", "session_id", "request_id"}}
                validate_task_input(kind, request)
                data = self.service.tasks.submit(
                    kind, request,
                    session_id=str(body.get("session_id") or ""),
                    request_id=str(body.get("request_id") or ""),
                )
                self._send_json(202, {"ok": True, "task": data})
            elif path.startswith("/api/tasks/") and path.endswith("/cancel"):
                task_id = path[len("/api/tasks/"):-len("/cancel")].strip("/")
                task = self.service.tasks.cancel(task_id)
                if task is None:
                    self._error(404, "TASK_NOT_FOUND", "任务不存在", request_id)
                else:
                    self._send_json(200, {"ok": True, "task": task})
            elif path.startswith("/api/tasks/") and path.endswith("/retry"):
                task_id = path[len("/api/tasks/"):-len("/retry")].strip("/")
                override = body.get("input") if isinstance(body.get("input"), dict) else None
                task = self.service.tasks.retry(task_id, request=override)
                if task is None:
                    self._error(404, "TASK_NOT_FOUND", "任务不存在", request_id)
                else:
                    self._send_json(202, {"ok": True, "task": task})
            elif path == "/api/knowledge/reload":
                self._send_json(200, self.service.reload_knowledge())
            else:
                self._error(404, "NOT_FOUND", "接口不存在", request_id)
                return
            elapsed = int((time.time() - started) * 1000)
            self.service.logger.info(
                "API %s status=200 ms=%s query=%s",
                path, elapsed, redact_sensitive(truncate(body.get("query") or body.get("question") or body.get("goal") or "", 60)),
            )
        except (RequestTooLarge, InputTooLong) as exc:
            code = "BODY_TOO_LARGE" if isinstance(exc, RequestTooLarge) else "INPUT_TOO_LONG"
            self._error(413, code, str(exc), request_id)
        except ValueError as exc:
            self._error(400, "BAD_REQUEST", str(exc), request_id)
        except Exception as exc:
            self.service.logger.error("API %s failed: %s\n%s", path, exc, traceback.format_exc())
            self._error(500, "INTERNAL_ERROR", "服务内部错误：" + redact_sensitive(truncate(exc, 160)), request_id)

    def _serve_static(self, path: str) -> None:
        if path in {"", "/"}:
            path = "/index.html"
        if not is_public_static(path):
            self._error(403, "FORBIDDEN", "静态资源不在允许列表")
            return
        rel = path.lstrip("/")
        candidate = (self.root / rel).resolve()
        try:
            candidate.relative_to(self.root.resolve())
        except ValueError:
            self._error(403, "FORBIDDEN", "非法路径")
            return
        if not candidate.is_file():
            self._error(404, "NOT_FOUND", "文件不存在")
            return
        mime, _ = mimetypes.guess_type(str(candidate))
        if candidate.suffix.lower() in {".html", ".css", ".js", ".json", ".svg", ".png", ".jpg", ".webp"}:
            mime = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".webp": "image/webp",
            }.get(candidate.suffix.lower(), mime or "application/octet-stream")
        body = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if candidate.suffix == ".html" else "public, max-age=300")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)


def create_server(settings: Settings | None = None, host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    settings = settings or load_settings()
    service = Service(settings)
    root = settings.root

    class Handler(EchoMindHandler):
        pass

    Handler.service = service
    Handler.root = root
    server = ThreadingHTTPServer((host or settings.host, port or settings.port), Handler)
    server.daemon_threads = True
    server.service = service  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EchoMind AI 歌单生成器")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--provider", choices=["auto", "cloud", "mock"], default=None)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.provider:
        settings = Settings(**{**settings.__dict__, "provider": args.provider})
    if args.host or args.port:
        settings = Settings(**{**settings.__dict__, "host": args.host or settings.host, "port": args.port or settings.port})

    server = create_server(settings, settings.host, settings.port)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}"
    print("=" * 64)
    print("EchoMind 2.0 · AI 歌单生成器")
    print(f"页面：{url}")
    print(f"健康检查：{url}/api/health")
    print(f"Provider：{settings.provider} / {settings.model}")
    print("按 Ctrl+C 停止")
    print("=" * 64)
    if not args.no_browser:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
