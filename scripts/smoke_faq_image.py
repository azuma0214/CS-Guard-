"""Run via stdin inside the built ShopBot image. No network or real API key."""
import os
from unittest.mock import patch

from shopbot import faq_runtime

settings = {
    "CSGUARD_TESTING": "0",
    "LLM_PROVIDER": "gemini",
    "LLM_API_KEY": "offline-placeholder",
    "LLM_EMBED_DAILY_CALL_LIMIT": "1",
    "LLM_EMBED_MODEL": "gemini-embedding-001",
}
with patch.dict(os.environ, settings), patch.object(faq_runtime, "load_dotenv"), \
        patch.object(faq_runtime, "GeminiLLMAdapter") as adapter:
    from shopbot.app import bot

    adapter.assert_called_once()
    assert bot.embed is adapter.return_value.embed
    matcher = bot.faq_matcher
    assert matcher is not None and matcher.rows
    _, _, vector = matcher.rows[0]
    assert matcher.match(vector)["action"] == "answer"
    adapter.return_value.embed.assert_not_called()
