"""实验6 · 单 Agent 运行时 Harness。

控制流程（全部由程序执行，不只写在提示词里）：
  接收目标 → 组织上下文 → 模型提出一个 JSON 动作
  → 动作解析/工具白名单/Schema 校验 → 人工确认（写工具）
  → 工具执行（超时/异常）→ 结果回传 → 模型继续或 final
  → 程序检查 final 是否满足成功标准 → 记录本次运行

边界：
- 一个 step = 一次模型决策；工具调用单独计数；
- 最大步数、工具次数、总时限、单次模型/工具时限、修正次数都由本类检查；
- cancel() 只能在下一次检查点停止等待，不能强杀正在执行的线程。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .llm import CloudLLM, LLMError, MockLLM
from .textutil import extract_json, truncate
from .tools import ToolError, ToolRegistry

SENSITIVE_KEYS = {"api_key", "apikey", "authorization", "token", "password", "secret"}


@dataclass
class HarnessConfig:
    max_steps: int = 6
    max_tool_calls: int = 6
    total_timeout: float = 240.0
    llm_timeout: float = 75.0
    tool_timeout: float = 5.0
    confirm_timeout: float = 20.0
    max_repairs: int = 2
    max_final_rejections: int = 2
    max_tokens: int = 1500
    native_tools: bool = False

    def validate(self) -> None:
        self.max_steps = max(1, min(int(self.max_steps), 12))
        self.max_tool_calls = max(1, min(int(self.max_tool_calls), 12))
        self.total_timeout = max(5.0, min(float(self.total_timeout), 900.0))
        self.llm_timeout = max(5.0, min(float(self.llm_timeout), self.total_timeout))
        self.tool_timeout = max(0.2, min(float(self.tool_timeout), 60.0))
        self.confirm_timeout = max(1.0, min(float(self.confirm_timeout), 120.0))
        self.max_repairs = max(0, min(int(self.max_repairs), 5))
        self.max_final_rejections = max(0, min(int(self.max_final_rejections), 5))


@dataclass
class RunState:
    run_id: str
    goal: str
    started_at: str
    started_monotonic: float
    messages: list[dict]
    trace: list[dict] = field(default_factory=list)
    steps: int = 0
    tool_calls: int = 0
    repair_count: int = 0
    final_rejections: int = 0
    observed_songs: dict[str, dict] = field(default_factory=dict)
    stats_seen: bool = False
    save_seen: bool = False
    confirmation_denied: bool = False
    status: str = "running"
    reason: str = ""
    final: dict | None = None


class AgentHarness:
    def __init__(self, llm: CloudLLM | MockLLM, tools: ToolRegistry, config: HarnessConfig | None = None,
                 *, log_dir: Path | None = None, run_dir: Path | None = None):
        self.llm = llm
        self.tools = tools
        self.config = config or HarnessConfig()
        self.config.validate()
        self.log_dir = Path(log_dir) if log_dir else Path("logs")
        self.run_dir = Path(run_dir) if run_dir else Path("lab6/outputs/runs")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._active: dict[str, threading.Event] = {}
        self._active_lock = threading.Lock()

    # ---------------- 停止控制 ----------------
    def cancel(self, run_id: str) -> bool:
        with self._active_lock:
            event = self._active.get(run_id)
        if event is None:
            return False
        event.set()
        return True

    def active_runs(self) -> list[str]:
        with self._active_lock:
            return list(self._active)

    # ---------------- 主入口 ----------------
    def run(self, goal: str, *, confirm: Callable[[dict], Any] | None = None,
            success_criteria: dict | None = None, metadata: dict | None = None) -> dict:
        goal = str(goal or "").strip()
        if not goal:
            return {"ok": False, "status": "failed", "reason": "goal 不能为空", "trace": []}
        if len(goal) > 1200:
            return {"ok": False, "status": "failed", "reason": "goal 超过 1200 字", "trace": []}

        criteria = success_criteria or default_success_criteria(goal)
        run_id = "run-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        stop_event = threading.Event()
        with self._active_lock:
            self._active[run_id] = stop_event

        started_wall = datetime.now().astimezone().isoformat(timespec="seconds")
        started = time.monotonic()
        deadline = started + self.config.total_timeout
        state = RunState(
            run_id=run_id, goal=goal, started_at=started_wall,
            started_monotonic=started,
            messages=[
                {"role": "system", "content": self._system_prompt()},
                {"role": "user", "content": self._goal_prompt(goal, criteria)},
            ],
        )

        try:
            if self.config.native_tools:
                self._loop_native(state, deadline, stop_event, confirm, criteria)
            else:
                self._loop(state, deadline, stop_event, confirm, criteria)
        except KeyboardInterrupt:
            state.status = "cancelled"
            state.reason = "用户中断（KeyboardInterrupt）"
        except Exception as exc:  # noqa: BLE001
            state.status = "failed"
            state.reason = f"{type(exc).__name__}: {exc}"
            state.trace.append({
                "step": state.steps, "event": "harness_exception", "status": "error",
                "detail": truncate(exc, 300),
            })
        finally:
            with self._active_lock:
                self._active.pop(run_id, None)

        duration_ms = int((time.monotonic() - started) * 1000)
        record = {
            "run_id": run_id,
            "goal": goal,
            "started_at": started_wall,
            "ended_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "duration_ms": duration_ms,
            "status": state.status,
            "reason": state.reason,
            "steps": state.steps,
            "tool_calls": state.tool_calls,
            "success_criteria": criteria,
            "final": state.final,
            "trace": state.trace,
            "messages": state.messages,
            "metadata": _redact(metadata or {}),
            "provider": getattr(self.llm, "provider", "unknown"),
            "model": getattr(self.llm, "last_model", "") or getattr(self.llm, "settings", None) and self.llm.settings.model,
        }
        self._write_record(record)
        return {"ok": state.status == "completed", **record}

    # ---------------- 循环 ----------------
    def _loop(self, state: RunState, deadline: float, stop_event: threading.Event,
              confirm: Callable[[dict], Any] | None, criteria: dict) -> None:
        while True:
            if stop_event.is_set():
                state.status = "cancelled"
                state.reason = "收到 cancel() 停止信号（在模型/工具调用之间检查）"
                return
            if time.monotonic() >= deadline:
                state.status = "timeout"
                state.reason = f"总运行时限 {self.config.total_timeout:g}s 已到"
                return
            if state.steps >= self.config.max_steps:
                state.status = "step_limit"
                state.reason = f"达到最大步数 {self.config.max_steps}（一步=一次模型决策）"
                return

            state.steps += 1
            step = state.steps
            remaining = max(1.0, deadline - time.monotonic())
            try:
                response = self.llm.complete(
                    state.messages,
                    max_tokens=self.config.max_tokens,
                    temperature=0,
                    json_mode=False,
                    timeout=min(self.config.llm_timeout, remaining),
                )
            except LLMError as exc:
                state.status = "model_error"
                state.reason = "模型调用失败：" + truncate(exc, 240)
                state.trace.append({"step": step, "event": "model", "status": "error",
                                    "detail": state.reason})
                return

            raw = response.content
            state.trace.append({
                "step": step, "event": "model", "status": "ok",
                "duration_ms": response.latency_ms,
                "raw": truncate(raw, 1500),
                "usage": response.usage,
            })
            state.messages.append({"role": "assistant", "content": raw})
            try:
                action = parse_action(raw)
            except ValueError as exc:
                state.repair_count += 1
                state.trace.append({"step": step, "event": "parse", "status": "error",
                                    "detail": truncate(exc, 300)})
                if state.repair_count > self.config.max_repairs:
                    state.status = "failed"
                    state.reason = "模型连续输出无法解析的动作：" + truncate(exc, 200)
                    return
                state.messages.append({
                    "role": "user",
                    "content": "HARNESS_ERROR 动作无法解析：" + str(exc) +
                               "。请只输出一个合法 JSON 动作，不要 Markdown。",
                })
                continue

            if action["action"] == "final":
                check = self._check_final(action, state, criteria)
                state.trace.append({
                    "step": step, "event": "final_check", "status": "ok" if check["ok"] else "rejected",
                    "detail": check["reason"],
                    "song_ids": action.get("song_ids", []),
                })
                if check["ok"]:
                    state.status = "completed"
                    state.reason = check["reason"]
                    state.final = {**action, "save_skipped": check.get("save_skipped", False)}
                    return
                state.final_rejections += 1
                if state.final_rejections > self.config.max_final_rejections:
                    state.status = "failed"
                    state.reason = "最终结果未通过程序检查：" + check["reason"]
                    return
                state.messages.append({
                    "role": "user",
                    "content": "FINAL_REJECTED 最终结果未通过程序检查：" + check["reason"] +
                               "。请根据已经获得的工具结果修正 final；不要编造歌曲 id。",
                })
                continue

            # action == tool
            name = action["tool"]
            args = action["arguments"]
            try:
                spec, normalized = self.tools.validate(name, args)
            except ToolError as exc:
                state.repair_count += 1
                state.trace.append({
                    "step": step, "event": "tool_validate", "status": "error",
                    "tool": name, "arguments": args,
                    "detail": f"{exc.code}: {exc.message}",
                })
                state.messages.append({
                    "role": "user",
                    "content": "TOOL_ERROR " + json.dumps({
                        "tool": name, "error": {"code": exc.code, "message": exc.message, "field": exc.field},
                    }, ensure_ascii=False) + "。请修正参数后重试，或结束任务。",
                })
                if state.repair_count > self.config.max_repairs:
                    state.status = "failed"
                    state.reason = "工具参数连续失败：" + exc.message
                    return
                continue

            if state.tool_calls >= self.config.max_tool_calls:
                state.status = "tool_limit"
                state.reason = f"达到最大工具调用次数 {self.config.max_tool_calls}"
                return

            # 人工确认：必须在执行写工具之前
            if spec.requires_confirmation:
                request = {
                    "run_id": state.run_id,
                    "tool": name,
                    "arguments": normalized,
                    "preview": self.tools.preview(name, normalized),
                    "timeout_seconds": self.config.confirm_timeout,
                }
                decision, confirm_ms = self._ask_confirmation(confirm, request)
                state.trace.append({
                    "step": step, "event": "confirmation", "status": decision,
                    "tool": name, "duration_ms": confirm_ms,
                    "detail": request["preview"].get("summary", ""),
                })
                if decision != "approved":
                    state.confirmation_denied = True
                    state.messages.append({
                        "role": "user",
                        "content": "CONFIRMATION_DENIED " + json.dumps({
                            "tool": name, "decision": decision,
                            "message": "用户未同意执行该写操作，工具没有执行。不要重复请求保存；请说明未保存并结束任务。",
                        }, ensure_ascii=False),
                    })
                    continue

            state.tool_calls += 1
            started = time.perf_counter()
            result = self.tools.call(name, normalized)
            elapsed = int((time.perf_counter() - started) * 1000)
            state.trace.append({
                "step": step, "event": "tool", "tool": name,
                "status": "ok" if result.get("ok") else "error",
                "duration_ms": elapsed,
                "arguments": _summarize_args(normalized),
                "result": _summarize_result(result),
            })
            state.messages.append({
                "role": "user",
                "content": "TOOL_RESULT " + json.dumps(result, ensure_ascii=False),
            })
            if result.get("ok"):
                if name == "search_songs":
                    for song in result.get("result", {}).get("songs", []):
                        state.observed_songs[song["id"]] = song
                elif name == "playlist_stats":
                    state.stats_seen = True
                elif name == "save_playlist":
                    state.save_seen = True
            else:
                state.repair_count += 1
                if state.repair_count > self.config.max_repairs:
                    state.status = "failed"
                    state.reason = "工具连续失败：" + (result.get("error", {}) or {}).get("message", "")
                    return

    # ---------------- 原生工具调用循环 ----------------
    def _loop_native(self, state: RunState, deadline: float, stop_event: threading.Event,
                     confirm: Callable[[dict], Any] | None, criteria: dict) -> None:
        while True:
            if stop_event.is_set():
                state.status = "cancelled"
                state.reason = "收到 cancel() 停止信号（在模型/工具调用之间检查）"
                return
            if time.monotonic() >= deadline:
                state.status = "timeout"
                state.reason = f"总运行时限 {self.config.total_timeout:g}s 已到"
                return
            if state.steps >= self.config.max_steps:
                state.status = "step_limit"
                state.reason = f"达到最大步数 {self.config.max_steps}（一步=一次模型决策）"
                return

            state.steps += 1
            step = state.steps
            remaining = max(1.0, deadline - time.monotonic())
            try:
                response = self.llm.complete(
                    state.messages,
                    max_tokens=self.config.max_tokens,
                    temperature=0,
                    json_mode=False,
                    timeout=min(self.config.llm_timeout, remaining),
                    tools=self.tools.native_schemas(),
                    tool_choice="auto",
                )
            except LLMError as exc:
                state.status = "model_error"
                state.reason = "模型调用失败：" + truncate(exc, 240)
                state.trace.append({"step": step, "event": "model", "status": "error",
                                    "detail": state.reason})
                return

            calls = response.tool_calls or []
            state.trace.append({
                "step": step, "event": "model", "status": "ok",
                "duration_ms": response.latency_ms,
                "raw": truncate(response.content, 1000),
                "tool_calls": [c.get("function", {}).get("name") for c in calls],
                "usage": response.usage,
            })
            if not calls:
                # 兼容模型偶尔直接输出 final JSON 文本；否则反馈并停止。
                try:
                    action = parse_action(response.content)
                except ValueError as exc:
                    state.status = "failed"
                    state.reason = "模型没有发起工具调用，也没有给出可解析的 final：" + truncate(exc, 200)
                    return
                if action["action"] == "final":
                    check = self._check_final(action, state, criteria)
                    state.trace.append({"step": step, "event": "final_check",
                                        "status": "ok" if check["ok"] else "rejected",
                                        "detail": check["reason"], "song_ids": action.get("song_ids", [])})
                    if check["ok"]:
                        state.status = "completed"
                        state.reason = check["reason"]
                        state.final = {**action, "save_skipped": check.get("save_skipped", False)}
                        return
                    state.final_rejections += 1
                    if state.final_rejections > self.config.max_final_rejections:
                        state.status = "failed"
                        state.reason = "最终结果未通过程序检查：" + check["reason"]
                        return
                    state.messages.append({"role": "user", "content": "FINAL_REJECTED " + check["reason"]})
                    continue
                state.status = "failed"
                state.reason = "模型没有发起工具调用"
                return

            state.messages.append({
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": calls,
            })
            for call in calls:
                fn = call.get("function") or {}
                name = str(fn.get("name") or "")
                call_id = str(call.get("id") or "call_" + uuid.uuid4().hex[:8])
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = None
                if not isinstance(args, dict):
                    self._native_tool_message(state, call_id, {
                        "ok": False, "error": {"code": "invalid_arguments",
                                               "message": "工具参数必须是合法 JSON 对象"},
                    })
                    state.repair_count += 1
                    if state.repair_count > self.config.max_repairs:
                        state.status = "failed"
                        state.reason = "模型连续给出非法工具参数"
                        return
                    continue

                if name == "submit_result":
                    try:
                        spec, normalized = self.tools.validate(name, args)
                    except ToolError as exc:
                        self._native_tool_message(state, call_id, {
                            "ok": False, "error": {"code": exc.code, "message": exc.message, "field": exc.field},
                        })
                        state.repair_count += 1
                        if state.repair_count > self.config.max_repairs:
                            state.status = "failed"
                            state.reason = "submit_result 参数连续失败：" + exc.message
                            return
                        continue
                    state.tool_calls += 1
                    action = {"action": "final", "answer": normalized["answer"],
                              "song_ids": normalized["song_ids"], "reason": "submit_result"}
                    check = self._check_final(action, state, criteria)
                    state.trace.append({"step": step, "event": "final_check",
                                        "status": "ok" if check["ok"] else "rejected",
                                        "detail": check["reason"], "song_ids": normalized["song_ids"]})
                    if check["ok"]:
                        self._native_tool_message(state, call_id, {"ok": True, "accepted": True})
                        state.status = "completed"
                        state.reason = check["reason"]
                        state.final = {**action, "save_skipped": check.get("save_skipped", False)}
                        return
                    self._native_tool_message(state, call_id, {
                        "ok": False, "error": {"code": "final_rejected", "message": check["reason"]},
                    })
                    state.final_rejections += 1
                    if state.final_rejections > self.config.max_final_rejections:
                        state.status = "failed"
                        state.reason = "最终结果未通过程序检查：" + check["reason"]
                        return
                    continue

                if state.tool_calls >= self.config.max_tool_calls:
                    state.status = "tool_limit"
                    state.reason = f"达到最大工具调用次数 {self.config.max_tool_calls}"
                    return
                try:
                    spec, normalized = self.tools.validate(name, args)
                except ToolError as exc:
                    state.repair_count += 1
                    state.trace.append({"step": step, "event": "tool_validate", "status": "error",
                                        "tool": name, "arguments": args,
                                        "detail": f"{exc.code}: {exc.message}"})
                    self._native_tool_message(state, call_id, {
                        "ok": False, "error": {"code": exc.code, "message": exc.message, "field": exc.field},
                    })
                    if state.repair_count > self.config.max_repairs:
                        state.status = "failed"
                        state.reason = "工具参数连续失败：" + exc.message
                        return
                    continue

                if spec.requires_confirmation:
                    request = {
                        "run_id": state.run_id, "tool": name, "arguments": normalized,
                        "preview": self.tools.preview(name, normalized),
                        "timeout_seconds": self.config.confirm_timeout,
                    }
                    decision, confirm_ms = self._ask_confirmation(confirm, request)
                    state.trace.append({"step": step, "event": "confirmation", "status": decision,
                                        "tool": name, "duration_ms": confirm_ms,
                                        "detail": request["preview"].get("summary", "")})
                    if decision != "approved":
                        state.confirmation_denied = True
                        self._native_tool_message(state, call_id, {
                            "ok": False, "error": {"code": "confirmation_denied",
                                                   "message": "用户未同意执行该写操作，工具没有执行。"},
                        })
                        continue

                state.tool_calls += 1
                started = time.perf_counter()
                result = self.tools.call(name, normalized)
                elapsed = int((time.perf_counter() - started) * 1000)
                state.trace.append({
                    "step": step, "event": "tool", "tool": name,
                    "status": "ok" if result.get("ok") else "error",
                    "duration_ms": elapsed,
                    "arguments": _summarize_args(normalized),
                    "result": _summarize_result(result),
                })
                self._native_tool_message(state, call_id, result)
                if result.get("ok"):
                    if name == "search_songs":
                        for song in result.get("result", {}).get("songs", []):
                            state.observed_songs[song["id"]] = song
                    elif name == "playlist_stats":
                        state.stats_seen = True
                    elif name == "save_playlist":
                        state.save_seen = True
                else:
                    state.repair_count += 1
                    if state.repair_count > self.config.max_repairs:
                        state.status = "failed"
                        state.reason = "工具连续失败：" + (result.get("error", {}) or {}).get("message", "")
                        return

    @staticmethod
    def _native_tool_message(state: RunState, call_id: str, payload: dict) -> None:
        state.messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(payload, ensure_ascii=False),
        })

    # ---------------- 最终检查 ----------------
    def _check_final(self, action: dict, state: RunState, criteria: dict) -> dict:
        answer = str(action.get("answer") or "").strip()
        if len(answer) < 8:
            return {"ok": False, "reason": "final.answer 太短"}
        if criteria.get("require_song_ids"):
            ids = action.get("song_ids")
            if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
                return {"ok": False, "reason": "final.song_ids 必须是字符串数组"}
            if not 4 <= len(ids) <= 8:
                return {"ok": False, "reason": "final.song_ids 需要 4–8 首"}
            if len(ids) != len(set(ids)):
                return {"ok": False, "reason": "final.song_ids 不能重复"}
            unknown = [x for x in ids if x not in state.observed_songs]
            if unknown:
                return {"ok": False, "reason": "final.song_ids 含未在 search_songs 结果中的 id：" + ", ".join(unknown)}
            selected = [state.observed_songs[x] for x in ids]
            artists = {}
            for song in selected:
                artists[song["artist"]] = artists.get(song["artist"], 0) + 1
            if artists and max(artists.values()) > 2:
                return {"ok": False, "reason": "同一歌手超过 2 首：" + json.dumps(artists, ensure_ascii=False)}
        if criteria.get("require_stats") and not state.stats_seen:
            return {"ok": False, "reason": "目标要求统计，但没有成功调用 playlist_stats"}
        if criteria.get("require_save") and not state.save_seen:
            if state.confirmation_denied and any(w in answer for w in ("未保存", "拒绝", "没有保存", "未写入")):
                return {"ok": True, "reason": "用户拒绝保存，Agent 正确说明未保存", "save_skipped": True}
            return {"ok": False, "reason": "目标要求保存，但没有成功执行 save_playlist"}
        return {"ok": True, "reason": "最终结果满足成功标准", "save_skipped": False}

    # ---------------- 确认与提示词 ----------------
    def _ask_confirmation(self, confirm: Callable[[dict], Any] | None, request: dict) -> tuple[str, int]:
        started = time.perf_counter()
        if confirm is None:
            return "rejected_no_callback", int((time.perf_counter() - started) * 1000)
        box: dict[str, Any] = {}

        def call():
            try:
                box["value"] = confirm(request)
            except Exception as exc:  # noqa: BLE001
                box["error"] = str(exc)

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        thread.join(timeout=self.config.confirm_timeout)
        elapsed = int((time.perf_counter() - started) * 1000)
        if thread.is_alive():
            return "timeout", elapsed
        if "error" in box:
            return "error", elapsed
        return normalize_decision(box.get("value")), elapsed

    def _system_prompt(self) -> str:
        if self.config.native_tools:
            return (
                "你是 EchoMind 的单 Agent。使用提供的工具完成目标，不要编造歌曲、歌手、能量或统计数字。\n"
                "工作顺序：先调用 search_songs 获取候选，再调用 playlist_stats 统计，"
                "最后调用 submit_result(answer, song_ids) 提交结果。\n"
                "参数使用中文标签；moods/scenes/genres 使用数组；song_ids 只能来自 search_songs 的返回。\n"
                "save_playlist 是写操作，Harness 会请求用户确认；用户拒绝后不要再次请求保存。\n"
                "目标没有要求保存时不要调用 save_playlist。"
            )
        return (
            "你是 EchoMind 的单 Agent，只输出一个 JSON 动作，不要 Markdown。\n"
            "动作格式：\n"
            "{\"action\":\"tool\",\"tool\":\"工具名\",\"arguments\":{...},\"reason\":\"...\"}\n"
            "{\"action\":\"final\",\"answer\":\"...\",\"song_ids\":[\"s01\"],\"reason\":\"...\"}\n"
            "可用工具：\n"
            "- search_songs：moods/scenes/genres 为数组，lang 为 any/华语/英语/纯音乐，energy_min/max 为 0-100，limit 为 1-12。\n"
            "- playlist_stats：song_ids 为 1-12 个曲库 id 的数组。\n"
            "- save_playlist：title 1-40 字，song_ids 为 4-12 个 id；写操作，Harness 会请求用户确认。\n"
            "常用标签：情绪=治愈/元气/深夜/孤独/怀旧/浪漫/专注/热血/平静/忧郁；"
            "场景=通勤/学习/健身/睡前/咖啡馆/雨天/派对/旅行/加班/独处/深夜。\n"
            "规则：只能使用注册工具；先 search_songs 获取候选，再 playlist_stats 统计；"
            "final.song_ids 只能来自 search_songs 返回；不要编造歌曲、歌手、能量或统计数字；"
            "目标没有要求保存时不要调用 save_playlist。"
        )

    def _goal_prompt(self, goal: str, criteria: dict) -> str:
        return (
            "## 任务目标\n" + goal + "\n\n"
            "## 程序检查的成功标准\n" + json.dumps(criteria, ensure_ascii=False) + "\n\n"
            "## 运行限制\n"
            f"最多 {self.config.max_steps} 步；最多 {self.config.max_tool_calls} 次工具调用；"
            f"总时限 {self.config.total_timeout:g}s。\n" +
            ("完成后调用 submit_result 提交 answer 与 song_ids，不要只输出文本。"
             if self.config.native_tools else
             "请从一次工具调用开始；获得足够信息后输出 final。")
        )

    # ---------------- 日志 ----------------
    def _write_record(self, record: dict) -> None:
        record = _redact(record)
        path = self.run_dir / f"{record['run_id']}.json"
        try:
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
        summary = {
            "run_id": record["run_id"],
            "ts": record["started_at"],
            "goal": truncate(record["goal"], 160),
            "status": record["status"],
            "reason": truncate(record["reason"], 240),
            "steps": record["steps"],
            "tool_calls": record["tool_calls"],
            "duration_ms": record["duration_ms"],
            "tools": [{"tool": t.get("tool"), "status": t.get("status")}
                      for t in record["trace"] if t.get("event") == "tool"],
            "final_song_ids": (record.get("final") or {}).get("song_ids", []),
            "model": record.get("model", ""),
            "provider": record.get("provider", ""),
        }
        try:
            with (self.log_dir / "agent_runs.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
        except OSError:
            pass


def parse_action(raw: str) -> dict:
    """解析一个动作。

    Pollinations 的 gpt-oss 有时把正文放在 reasoning、content 为空；
    因此除了标准 extract_json，还会扫描文本中所有平衡 JSON 对象，
    取最后一个带 action/tool/answer 的对象作为动作。程序仍会做 Schema 校验。
    """
    value = None
    try:
        value = extract_json(raw)
    except ValueError:
        value = None

    candidates = []
    text = str(raw or "")
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        depth = 0
        in_str = False
        escape = False
        for end in range(start, len(text)):
            c = text[end]
            if in_str:
                if escape:
                    escape = False
                elif c == "\\":
                    escape = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:end + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(obj, dict) and any(k in obj for k in ("action", "tool", "answer")):
                        candidates.append(obj)
                    break
    if candidates:
        value = candidates[-1]
    if not isinstance(value, dict):
        raise ValueError("动作必须是 JSON 对象")
    action = value.get("action")
    if action is None:
        if "tool" in value:
            action = "tool"
        elif "answer" in value:
            action = "final"
    if action == "tool":
        tool = value.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            raise ValueError("tool 动作缺少 tool 名称")
        args = value.get("arguments", {})
        if not isinstance(args, dict):
            raise ValueError("tool 动作的 arguments 必须是对象")
        return {"action": "tool", "tool": tool.strip(), "arguments": args, "reason": str(value.get("reason", ""))}
    if action == "final":
        song_ids = value.get("song_ids", [])
        if song_ids is None:
            song_ids = []
        if not isinstance(song_ids, list):
            raise ValueError("final 的 song_ids 必须是数组")
        return {"action": "final", "answer": str(value.get("answer", "")),
                "song_ids": song_ids, "reason": str(value.get("reason", ""))}
    raise ValueError("action 只能是 tool 或 final")


def default_success_criteria(goal: str) -> dict:
    no_save = any(word in goal for word in ("不要保存", "不保存", "无需保存", "不要写入", "不写入"))
    return {
        "require_song_ids": ("歌单" in goal) or ("song" in goal.lower()),
        "require_stats": "统计" in goal,
        "require_save": ("保存" in goal) and not no_save,
    }


def normalize_decision(value: Any) -> str:
    if value is True:
        return "approved"
    if value is False or value is None:
        return "rejected"
    text = str(value).strip().lower()
    if text in {"approve", "approved", "yes", "y", "同意", "允许"}:
        return "approved"
    if text in {"reject", "rejected", "no", "n", "拒绝", "不允许"}:
        return "rejected"
    if text in {"timeout", "timed_out"}:
        return "timeout"
    return "rejected"


def _summarize_args(args: dict) -> dict:
    out = {}
    for key, value in args.items():
        if key.lower() in SENSITIVE_KEYS:
            out[key] = "***"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
        else:
            out[key] = json.loads(json.dumps(value, ensure_ascii=False))
    return out


def _summarize_result(result: dict) -> dict:
    if not result.get("ok"):
        return {"ok": False, "error": result.get("error", {})}
    body = result.get("result", {})
    if "songs" in body:
        return {"ok": True, "count": body.get("count"),
                "song_ids": [s["id"] for s in body.get("songs", [])],
                "total_matched": body.get("total_matched")}
    return {"ok": True, "result": body}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                out[key] = "***"
            else:
                out[key] = _redact(item)
        return out
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return value.replace("\x00", "")
    return value
