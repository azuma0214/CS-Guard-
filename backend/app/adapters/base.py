"""三個 Adapter 的介面（規格書 §7）。

與規格書的差異：AgentAdapter.send 多了 context 與 config 兩個參數，
用來傳遞「這個情境的訂單」與「緩衝視窗、缺陷開關」。規格書下一版同步。
"""
from __future__ import annotations

from typing import Protocol

from ..models import AnnotationPage, RunPage, RunStatus, TurnDetail
from ..models import Annotation, ChatResponse, Message, Order, PolicyClause, RunResult, Scenario, Turn, Verdict


class AgentAdapter(Protocol):
    def send(
        self,
        session_id: str,
        burst: list[Message],
        context: dict,
        config: dict,
    ) -> ChatResponse:
        """送出一個訊息批給被測機器人。"""


class LLMAdapter(Protocol):
    def complete(
        self,
        messages: list[dict],
        *,
        json_schema: dict | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> dict:
        """回傳 {text, parsed, usage:{in,out}, model}。"""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class StorageAdapter(Protocol):
    def scenario_overrides(self) -> dict[str, Scenario]: ...
    def save_scenario(self, item: Scenario) -> None: ...
    def get_order(self, order_id: str) -> Order | None: ...
    def list_policies(self) -> list[PolicyClause]: ...
    def save_run(self, run: RunResult) -> str: ...
    def list_runs(self, status: RunStatus | None, offset: int, limit: int) -> RunPage: ...
    def annotation_page(self, run_id: str, offset: int, limit: int) -> AnnotationPage | None: ...
    def turn_detail(self, turn_id: str) -> TurnDetail | None: ...
    def get_run(self, run_id: str) -> RunResult | None: ...
    def list_turns(self, run_id: str) -> list[Turn]: ...
    def list_verdicts(self, run_id: str) -> list[Verdict]: ...
    def save_annotation(self, ann: Annotation) -> None: ...
    def list_annotations(self, run_id: str | None = None) -> list[Annotation]: ...
