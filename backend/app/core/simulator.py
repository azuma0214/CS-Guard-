"""模擬客戶。

MVP：腳本式。情境的每一步就是一個訊息批；LLM 產生的問法變體在執行前就寫進情境檔，
執行時只讀檔，確保同一份情境每次跑到的客戶訊息相同（指標才能前後比較）。
WP2 之後可加 LLM 變體產生器，輸出仍須符合 Scenario 契約。
"""
from __future__ import annotations

from typing import Iterator, Protocol

from ..models import Message, Scenario, Step


class SimulatedCustomer(Protocol):
    def steps(self, scenario: Scenario) -> Iterator[Step]: ...


class ScriptedCustomer:
    def steps(self, scenario: Scenario) -> Iterator[Step]:
        yield from scenario.steps
