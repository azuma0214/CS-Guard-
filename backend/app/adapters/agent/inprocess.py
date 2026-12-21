"""直接在同一個行程內呼叫 ShopBot 引擎。測試與本機開發用，不需要啟動第二個服務。"""
from __future__ import annotations

from ...models import BotConfig, ChatContext, ChatRequest, ChatResponse, Message


class InProcessAgentAdapter:
    def __init__(self, engine):
        self._engine = engine  # shopbot.engine.ShopBot

    def send(self, session_id: str, burst: list[Message], context: dict, config: dict) -> ChatResponse:
        req = ChatRequest(
            session_id=session_id,
            burst=burst,
            config=BotConfig(**config),
            context=ChatContext(**context),
        )
        return self._engine.chat(req)
