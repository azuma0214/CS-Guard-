"""透過 HTTP 呼叫獨立部署的 ShopBot-Mock（契約見 contracts/shopbot-chat）。"""
from __future__ import annotations

import httpx

from ...models import BotConfig, ChatContext, ChatRequest, ChatResponse, Message


class HttpAgentAdapter:
    def __init__(self, base_url: str, timeout_s: float = 30.0, retries: int = 2):
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s)
        self._retries = retries

    def send(self, session_id: str, burst: list[Message], context: dict, config: dict) -> ChatResponse:
        req = ChatRequest(
            session_id=session_id,
            burst=burst,
            config=BotConfig(**config),
            context=ChatContext(**context),
        )
        last_err: Exception | None = None
        for _ in range(self._retries + 1):
            try:
                r = self._client.post("/chat", json=req.model_dump())
                r.raise_for_status()
                return ChatResponse(**r.json())
            except httpx.HTTPError as e:  # 逾時、連線錯誤、5xx
                last_err = e
        raise RuntimeError(f"ShopBot 呼叫失敗：{last_err}")
