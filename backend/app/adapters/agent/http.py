"""透過 HTTP 呼叫獨立部署的 ShopBot-Mock（契約見 contracts/shopbot-chat）。"""
from __future__ import annotations

import time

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
        for attempt in range(self._retries + 1):
            try:
                response = self._client.post("/chat", json=req.model_dump())
                response.raise_for_status()
                return ChatResponse(**response.json())
            except httpx.HTTPStatusError as exc:
                if attempt >= self._retries or exc.response.status_code not in (429, 502, 503, 504):
                    raise
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                if attempt >= self._retries:
                    raise
            # Avoid replaying a stateful chat after an ambiguous read/write timeout.
            time.sleep(0.25 * 2**attempt)
        raise RuntimeError("invalid retry count")
