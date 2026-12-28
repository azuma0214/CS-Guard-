"""Load the approved FAQ vectors and matching embedding adapter for ShopBot."""
from __future__ import annotations

import json
import logging
import os

from app.adapters.llm.factory import load_dotenv, make_llm
from app.adapters.llm.gemini import LLMError
from app.config import DATA
from app.core.rag.faq_match import FaqMatcher

LOGGER = logging.getLogger(__name__)


def build_faq_runtime(preferred_adapter=None):
    """Return (matcher, embed) only when runtime and cached vector models agree."""
    adapter = preferred_adapter
    if not callable(getattr(adapter, "embed", None)):
        load_dotenv()
        if os.environ.get("LLM_PROVIDER", "mock").strip().lower() != "gemini":
            LOGGER.info("FAQ similarity is inactive; LLM_PROVIDER is not gemini")
            return None, None
        env = dict(os.environ)
        try:
            call_limit = int(env.get("LLM_DAILY_CALL_LIMIT") or 0)
        except ValueError:
            call_limit = 0
        if call_limit <= 0:
            LOGGER.warning("FAQ similarity is inactive; set LLM_DAILY_CALL_LIMIT to a positive value")
            return None, None
        # The embedding endpoint does not use a text generation model.
        env["LLM_MODEL"] = env.get("LLM_MODEL") or "embedding-only"
        try:
            adapter = make_llm(env)
        except (LLMError, ValueError):
            LOGGER.warning("FAQ similarity is inactive; embedding adapter configuration is unavailable")
            return None, None

    model = getattr(adapter, "embed_model", None)
    if not model:
        LOGGER.info("FAQ similarity is inactive; embedding adapter has no model identity")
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
