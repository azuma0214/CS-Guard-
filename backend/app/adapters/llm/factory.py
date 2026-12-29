"""依環境變數建立 LLMAdapter（規格書 §7.2：以設定檔切換供應商）。"""
from __future__ import annotations

import os
from pathlib import Path

from ...config import ROOT
from .gemini import DailyCallLimiter, GeminiLLMAdapter, LLMError
from .mock import MockLLMAdapter

USAGE_FILE = ROOT / ".llm_usage.json"  # 當天呼叫次數；已列入 .gitignore


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """讀 .env 的 KEY=VALUE。已在環境變數中的值優先，不覆蓋。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


def make_llm(env: dict | None = None):
    env = dict(os.environ) if env is None else env
    provider = (env.get("LLM_PROVIDER") or "mock").lower()
    if provider == "mock":
        return MockLLMAdapter()
    if provider == "gemini":
        limit = int(env.get("LLM_DAILY_CALL_LIMIT") or 0)
        return GeminiLLMAdapter(
            env.get("LLM_API_KEY", ""),
            env.get("LLM_MODEL", ""),
            limiter=DailyCallLimiter(limit, Path(env.get("LLM_USAGE_FILE") or USAGE_FILE)),
            min_interval_s=float(env.get("LLM_MIN_INTERVAL_SECONDS") or 0),
            embed_model=env.get("LLM_EMBED_MODEL") or "gemini-embedding-001",
        )
    raise LLMError(f"不支援的 LLM_PROVIDER：{provider}（目前有 gemini、mock）")
