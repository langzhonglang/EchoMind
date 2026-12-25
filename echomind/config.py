"""运行配置。

所有敏感配置只从环境变量（或未入库的 .env）读取，不写入代码与日志。
默认使用 Pollinations 的 OpenAI 兼容接口做课程演示；没有网络或调用失败时，
可降级为本地确定性 fallback，保证界面仍可演示。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """极简 .env 读取：只补充尚未存在的环境变量，不覆盖 shell 配置。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    host: str = "127.0.0.1"
    port: int = 8765
    provider: str = "auto"          # auto | cloud | mock
    base_url: str = "https://text.pollinations.ai/openai"
    api_key: str = ""
    model: str = "openai-fast"
    timeout: float = 45.0
    temperature: float = 0.2
    max_tokens: int = 1400
    top_k: int = 4
    fallback_to_mock: bool = True
    compose_with_llm: bool = False
    ask_api_fallback: bool = True
    log_prompts: bool = False
    log_dir: Path = ROOT / "logs"
    knowledge_dir: Path = ROOT / "knowledge"
    catalog_path: Path = ROOT / "data" / "songs.json"
    saved_playlists_path: Path = ROOT / "data" / "saved_playlists.json"
    agent_run_dir: Path = ROOT / "lab6" / "outputs" / "runs"
    agent_max_steps: int = 6
    agent_max_tool_calls: int = 6
    agent_total_timeout: float = 240.0
    agent_llm_timeout: float = 75.0
    agent_tool_timeout: float = 5.0
    agent_confirm_timeout: float = 20.0
    request_body_limit: int = 64 * 1024

    @property
    def knowledge_index_path(self) -> Path:
        return self.knowledge_dir / "index.json"

    @property
    def is_cloud_configured(self) -> bool:
        return bool(self.base_url) and bool(self.model)

    def public_dict(self) -> dict:
        """可以安全返回给前端的配置，不含 api_key。"""
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url_host": self.base_url.split("/")[2] if "://" in self.base_url else "",
            "timeout_seconds": self.timeout,
            "top_k": self.top_k,
            "fallback_to_mock": self.fallback_to_mock,
            "compose_with_llm": self.compose_with_llm,
            "api_key_configured": bool(self.api_key),
        }


def load_settings(root: Path | None = None) -> Settings:
    root = Path(root or ROOT)
    _load_dotenv(root / ".env")

    provider = os.environ.get("ECHOMIND_PROVIDER", "auto").strip().lower()
    if provider not in {"auto", "cloud", "mock"}:
        provider = "auto"

    return Settings(
        root=root,
        host=os.environ.get("ECHOMIND_HOST", "127.0.0.1"),
        port=_env_int("ECHOMIND_PORT", 8765),
        provider=provider,
        base_url=os.environ.get("ECHOMIND_BASE_URL", "https://text.pollinations.ai/openai").strip(),
        api_key=os.environ.get("ECHOMIND_API_KEY", "").strip(),
        model=os.environ.get("ECHOMIND_MODEL", "openai-fast").strip(),
        timeout=_env_float("ECHOMIND_TIMEOUT", 45.0),
        temperature=_env_float("ECHOMIND_TEMPERATURE", 0.2),
        max_tokens=_env_int("ECHOMIND_MAX_TOKENS", 1400),
        top_k=_env_int("ECHOMIND_TOP_K", 4),
        fallback_to_mock=_env_bool("ECHOMIND_FALLBACK", True),
        compose_with_llm=_env_bool("ECHOMIND_COMPOSE_LLM", False),
        ask_api_fallback=_env_bool("ECHOMIND_ASK_FALLBACK", True),
        log_prompts=_env_bool("ECHOMIND_LOG_PROMPTS", False),
        log_dir=root / "logs",
        knowledge_dir=root / "knowledge",
        catalog_path=root / "data" / "songs.json",
        saved_playlists_path=root / "data" / "saved_playlists.json",
        agent_run_dir=root / "lab6" / "outputs" / "runs",
        agent_max_steps=_env_int("ECHOMIND_AGENT_MAX_STEPS", 6),
        agent_max_tool_calls=_env_int("ECHOMIND_AGENT_MAX_TOOL_CALLS", 6),
        agent_total_timeout=_env_float("ECHOMIND_AGENT_TOTAL_TIMEOUT", 240.0),
        agent_llm_timeout=_env_float("ECHOMIND_AGENT_LLM_TIMEOUT", 75.0),
        agent_tool_timeout=_env_float("ECHOMIND_AGENT_TOOL_TIMEOUT", 5.0),
        agent_confirm_timeout=_env_float("ECHOMIND_AGENT_CONFIRM_TIMEOUT", 20.0),
    )
