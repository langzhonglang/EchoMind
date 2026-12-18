"""实验10 · 应用安全边界：路径白名单、日志脱敏、任务输入约束。"""
from __future__ import annotations

import re
from typing import Any


class InputTooLong(ValueError):
    """任务输入超过字段上限。"""


SENSITIVE_KEYS = {"api_key", "apikey", "authorization", "token", "password", "secret"}
_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{8,}"), "sk-***"),
    (re.compile(r"(?i)Bearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer ***"),
    (re.compile(r"(?i)(api[_-]?key|token|password)\s*[:=]\s*[^\s,;]+"), r"\1=***"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "***@***"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "***"),
]
PUBLIC_STATIC_FILES = {
    "/index.html",
    "/css/style.css",
    "/js/app.js",
    "/js/player.js",
    "/lab6/outputs/real_normal.json",
}
PUBLIC_STATIC_PREFIXES = ("/css/", "/js/")
TASK_LIMITS = {
    "generate": ("query", 2000),
    "ask": ("question", 1000),
    "agent": ("goal", 1200),
}


def redact_sensitive(text: str) -> str:
    """屏蔽密钥、Bearer、邮箱和手机号；只用于日志/错误展示，不修改模型输入。"""
    value = str(text or "")
    for pattern, replacement in _PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def redact_value(value: Any) -> Any:
    """递归脱敏日志记录；敏感字段名直接替换，字符串按模式替换。"""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                out[key] = "***"
            else:
                out[key] = redact_value(item)
        return out
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_sensitive(value.replace("\x00", ""))
    return value


def validate_task_input(kind: str, request: dict) -> None:
    """任务入口和后台执行前都调用；空值仍由原 runner 报错，这里先挡住非法类型/超长。"""
    if kind not in TASK_LIMITS:
        raise ValueError("未知任务类型：" + str(kind))
    field, limit = TASK_LIMITS[kind]
    value = request.get(field)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{field} 必须是字符串")
    if isinstance(value, str) and len(value) > limit:
        raise InputTooLong(f"{field} 不能超过 {limit} 字")


def is_public_static(path: str) -> bool:
    """只允许前端真正需要的静态文件；日志、源码、文档、报告、数据文件不对外。"""
    if not path:
        return False
    if path in PUBLIC_STATIC_FILES:
        return True
    return any(path.startswith(prefix) for prefix in PUBLIC_STATIC_PREFIXES)
