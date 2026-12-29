"""Load the approved FAQ vectors and matching embedding adapter for ShopBot."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from app.adapters.llm.factory import load_dotenv
from app.adapters.llm.gemini import DailyCallLimiter, GeminiLLMAdapter, LLMError
from app.config import DATA, ROOT
from app.core.rag.faq_match import FaqMatcher

LOGGER = logging.getLogger(__name__)


def build_faq_runtime():
    """Return (matcher, embed) only when runtime and cached vector models agree."""
    if os.environ.get("CSGUARD_TESTING") == "1":
        LOGGER.info("FAQ similarity is disabled in test mode")
        return None, None
    load_dotenv()
    if os.environ.get("LLM_PROVIDER", "mock").strip().lower() != "gemini":
        LOGGER.info("FAQ similarity is inactive; LLM_PROVIDER is not gemini")
        return None, None

    env = dict(os.environ)
    try:
        call_limit = int(env.get("LLM_EMBED_DAILY_CALL_LIMIT") or 0)
        timeout_s = max(0.1, float(env.get("LLM_EMBED_TIMEOUT_SECONDS") or 8))
    except ValueError:
        call_limit, timeout_s = 0, 8.0
    if call_limit <= 0:
        LOGGER.warning("FAQ similarity is inactive; set LLM_EMBED_DAILY_CALL_LIMIT to a positive value")
        return None, None

    model = env.get("LLM_EMBED_MODEL") or "gemini-embedding-001"
    try:
        adapter = GeminiLLMAdapter(
            env.get("LLM_API_KEY", ""),
            "embedding-only",
            timeout_s=timeout_s,
            retries=0,
            limiter=DailyCallLimiter(
                call_limit,
                Path(env["LLM_EMBED_USAGE_FILE"])
                if env.get("LLM_EMBED_USAGE_FILE") else ROOT / ".faq_embedding_usage.json",
            ),
            min_interval_s=0,
            embed_model=model,
        )
    except (LLMError, ValueError):
        LOGGER.warning("FAQ similarity is inactive; embedding adapter configuration is unavailable")
        return None, None

    vectors_data = json.loads((DATA / "faq" / "vectors.json").read_text(encoding="utf-8"))
    thresholds = json.loads((DATA / "faq" / "thresholds.json").read_text(encoding="utf-8"))
    entries = json.loads((DATA / "faq" / "faq.json").read_text(encoding="utf-8"))
    if vectors_data.get("model") != model or thresholds.get("model") != model:
        LOGGER.warning("FAQ similarity is inactive; configured embedding model does not match cached vectors")
        return None, None
    matcher = FaqMatcher(entries, vectors_data["vectors"], thresholds)
    LOGGER.info("FAQ similarity is active with %s", model)
    return matcher, adapter.embed
