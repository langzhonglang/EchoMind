"""LLM 调用层：OpenAI 兼容云端接口 + 可复现的离线降级。

真实调用使用标准库 urllib，避免额外依赖。云端不可用时，Agent 会退回规则
fallback；该 fallback 的结果会在响应中标记 provider=mock，报告不会把两者混为一谈。
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .security import redact_value
from .textutil import iso_now, now_ms, truncate


class LLMError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass
class LLMResponse:
    content: str
    model: str
    provider: str
    latency_ms: int
    usage: dict = field(default_factory=dict)
    attempts: int = 1
    request_id: str = ""
    raw_model: str = ""
    tool_calls: list[dict] = field(default_factory=list)


class CallLogger:
    def __init__(self, log_dir: Path, enabled: bool = True):
        self.path = Path(log_dir) / "llm_calls.jsonl"
        self.enabled = enabled
        self._lock = threading.Lock()
        if enabled:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict) -> None:
        if not self.enabled:
            return
        record = redact_value(dict(record))
        record["ts"] = iso_now()
        try:
            line = json.dumps(record, ensure_ascii=False)
            with self._lock:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
        except OSError:
            # 日志失败不应影响主流程
            pass


class CloudLLM:
    provider = "cloud"

    def __init__(self, settings: Settings, logger: CallLogger | None = None):
        self.settings = settings
        self.logger = logger or CallLogger(settings.log_dir, settings.log_prompts)
        self.last_error = ""
        self.last_latency_ms = 0
        self.last_model = ""

    def complete(
        self,
        messages: list[dict],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        json_mode: bool = True,
        timeout: float | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ) -> LLMResponse:
        if not self.settings.base_url:
            raise LLMError("未配置 ECHOMIND_BASE_URL", retryable=False)

        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": self.settings.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.settings.max_tokens,
            "stream": False,
        }
        if json_mode and not tools:
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = "Bearer " + self.settings.api_key

        attempts = 0
        started = now_ms()
        last_exc: Exception | None = None
        current_payload = dict(payload)

        for attempt in range(1, 4):
            attempts = attempt
            req = urllib.request.Request(
                self.settings.base_url,
                data=json.dumps(current_payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout or self.settings.timeout) as resp:
                    raw_bytes = resp.read()
                    raw = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                content, tool_calls = self._extract_message(raw)
                if not content and not tool_calls:
                    raise LLMError("模型返回空内容", retryable=True)
                usage = raw.get("usage") or {}
                raw_model = str(raw.get("model") or "")
                result = LLMResponse(
                    content=content,
                    model=self.settings.model,
                    raw_model=raw_model,
                    provider=self.provider,
                    latency_ms=now_ms() - started,
                    usage=usage,
                    attempts=attempts,
                    request_id=str(raw.get("id") or ""),
                    tool_calls=tool_calls,
                )
                self.last_error = ""
                self.last_latency_ms = result.latency_ms
                self.last_model = raw_model or self.settings.model
                self._log(messages, payload, result, None)
                return result
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                retryable = exc.code in {408, 409, 425, 429, 500, 502, 503, 504}
                if exc.code == 402 and "FREE_LIMIT" in body:
                    retryable = True
                    wait_match = re.search(r"Retry after (\d+)s", body)
                    wait_seconds = min(35, int(wait_match.group(1)) + 1) if wait_match else 31
                    self.last_error = f"免费额度节流，等待 {wait_seconds}s 后重试"
                    time.sleep(wait_seconds)
                    continue
                # 某些 OpenAI 兼容服务不支持 response_format，退化为纯提示词 JSON
                if exc.code in {400, 404, 422} and "response_format" in current_payload:
                    current_payload.pop("response_format", None)
                    last_exc = LLMError(f"HTTP {exc.code}: {truncate(body, 200)}", status=exc.code, retryable=True)
                    continue
                last_exc = LLMError(f"HTTP {exc.code}: {truncate(body, 300)}", status=exc.code, retryable=retryable)
                if not retryable:
                    break
                time.sleep(0.9 * attempt)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = LLMError(f"连接失败: {truncate(exc, 220)}", retryable=True)
                time.sleep(0.9 * attempt)
            except json.JSONDecodeError as exc:
                last_exc = LLMError(f"响应不是合法 JSON: {truncate(exc, 200)}", retryable=True)
                time.sleep(0.5 * attempt)
            except LLMError as exc:
                last_exc = exc
                if not exc.retryable:
                    break
                time.sleep(0.5 * attempt)

        elapsed = now_ms() - started
        self.last_error = str(last_exc or "unknown LLM error")
        self.last_latency_ms = elapsed
        failed = LLMResponse(
            content="", model=self.settings.model, provider=self.provider,
            latency_ms=elapsed, attempts=attempts,
        )
        self._log(messages, payload, failed, self.last_error)
        raise last_exc or LLMError("LLM 调用失败")

    @staticmethod
    def _extract_message(raw: dict) -> tuple[str, list[dict]]:
        try:
            message = raw["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("响应缺少 choices[0].message", retryable=False)
        content = message.get("content")
        if isinstance(content, list):
            # 兼容部分服务返回的 content parts
            content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        tool_calls = message.get("tool_calls") or []
        if not isinstance(tool_calls, list):
            tool_calls = []
        # 原生工具调用时 content 可以为空；此时不要把 reasoning 当成动作。
        if not content and not tool_calls:
            content = message.get("reasoning_content") or message.get("reasoning") or ""
        return str(content or "").strip(), tool_calls

    @staticmethod
    def _extract_content(raw: dict) -> str:
        return CloudLLM._extract_message(raw)[0]

    def _log(self, messages: list[dict], payload: dict, result: LLMResponse, error: str | None) -> None:
        if not self.logger.enabled:
            return
        record = {
            "provider": self.provider,
            "model": self.settings.model,
            "raw_model": result.raw_model,
            "latency_ms": result.latency_ms,
            "attempts": result.attempts,
            "usage": result.usage,
            "request_id": result.request_id,
            "error": error or "",
            "request": {
                "messages": messages,
                "temperature": payload.get("temperature"),
                "max_tokens": payload.get("max_tokens"),
                "response_format": payload.get("response_format"),
            },
            "response": result.content,
            "tool_calls": result.tool_calls,
        }
        self.logger.write(record)


class MockLLM:
    """离线规则实现。仅用于无网络演示和单元测试，输出会显式标记 provider=mock。"""

    provider = "mock"

    def __init__(self, settings: Settings, logger: CallLogger | None = None):
        self.settings = settings
        self.logger = logger or CallLogger(settings.log_dir, False)
        self.last_error = ""
        self.last_latency_ms = 0
        self.last_model = "rule-fallback"

    def complete(self, messages: list[dict], **kwargs: Any) -> LLMResponse:
        started = now_ms()
        text = "\n".join(str(m.get("content", "")) for m in messages)
        from .planner import fallback_plan
        from .rag import extractive_answer

        if "歌单策划 Agent" in text:
            tail = text.rsplit("## 本次输入", 1)[-1]
            query = _between(tail, "用户：", "界面筛选：") or ""
            filters = _json_between(tail, "界面筛选：")
            result = fallback_plan(query, filters, note="mock")
        elif "知识库问答模块" in text:
            context = _between(text, "## 检索资料", "## 用户问题") or ""
            question = _between(text, "## 用户问题", None) or ""
            result = extractive_answer(question, context, mock=True)
        elif "歌单文案编辑" in text:
            result = {"title": "为此刻准备的一份歌单", "summary": "根据你的描述与歌曲元数据完成匹配。", "citation_ids": [], "track_notes": {}}
        else:
            question = _between(text, "问题：", None) or ""
            result = {"sufficient": False, "answer": "离线模式下不提供无资料回答。", "citations": [], "reason": "mock provider"}
        content = json.dumps(result, ensure_ascii=False)
        elapsed = max(1, now_ms() - started)
        self.last_latency_ms = elapsed
        self.last_error = ""
        return LLMResponse(
            content=content,
            model="rule-fallback",
            raw_model="rule-fallback",
            provider=self.provider,
            latency_ms=elapsed,
            usage={"prompt_tokens": max(1, len(text) // 3), "completion_tokens": max(1, len(content) // 3), "total_tokens": max(2, (len(text) + len(content)) // 3)},
            attempts=1,
        )


def _between(text: str, start: str, end: str | None) -> str:
    if start not in text:
        return ""
    rest = text.split(start, 1)[1]
    if end and end in rest:
        rest = rest.split(end, 1)[0]
    return rest.strip()


def _json_between(text: str, marker: str) -> dict:
    raw = _between(text, marker, None)
    try:
        from .textutil import extract_json
        value = extract_json(raw)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def build_llm(settings: Settings) -> CloudLLM | MockLLM:
    logger = CallLogger(settings.log_dir, settings.log_prompts)
    if settings.provider == "mock":
        return MockLLM(settings, logger)
    return CloudLLM(settings, logger)
