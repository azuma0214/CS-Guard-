"""LLMAdapter 的 Mock：可預先指定要回傳的文字，embedding 為確定性的偽向量。"""
from __future__ import annotations

import hashlib
import json


class MockLLMAdapter:
    def __init__(self, responses: list[str] | None = None, model: str = "mock-llm"):
        self._responses = list(responses or [])
        self._i = 0
        self.model = model
        self.calls: list[list[dict]] = []

    def complete(
        self,
        messages: list[dict],
        *,
        json_schema: dict | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> dict:
        self.calls.append(messages)
        text = self._responses[min(self._i, len(self._responses) - 1)] if self._responses else "{}"
        self._i += 1
        parsed = None
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            pass
        return {"text": text, "parsed": parsed, "usage": {"in": 0, "out": 0}, "model": self.model}

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            h = hashlib.sha256(t.encode("utf-8")).digest()
            out.append([b / 255.0 for b in h[:16]])
        return out
