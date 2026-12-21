"""AgentAdapter 的 Mock：讀預錄回覆，讓前端、Runner 不必等被測機器人就能開發。"""
from __future__ import annotations

from ...models import ChatResponse, Message, Reply


class MockAgentAdapter:
    def __init__(self, replies: list[str] | None = None, handoff: bool = False):
        self._replies = replies or ["（mock）已收到您的訊息。"]
        self._handoff = handoff
        self._i = 0

    def send(self, session_id: str, burst: list[Message], context: dict, config: dict) -> ChatResponse:
        text = self._replies[self._i % len(self._replies)]
        self._i += 1
        return ChatResponse(
            replies=[Reply(text=text, handoff=self._handoff, intent=None, entities={})],
            state="WAITING",
        )
