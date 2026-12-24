"""StorageAdapter 的記憶體版（Mock）。"""
from __future__ import annotations

from ...models import Annotation, Order, PolicyClause, RunResult, Scenario, Turn, Verdict


class MemoryStorageAdapter:
    def __init__(self, orders: dict[str, Order], policies: list[PolicyClause]):
        self._orders = orders
        self._policies = policies
        self._overrides: dict[str, Scenario] = {}
        self._runs: dict[str, RunResult] = {}
        self._annotations: dict[tuple[str, str], Annotation] = {}

    def scenario_overrides(self) -> dict[str, Scenario]:
        return self._overrides.copy()

    def save_scenario(self, item: Scenario) -> None:
        self._overrides[item.id] = item

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    def list_policies(self) -> list[PolicyClause]:
        return list(self._policies)

    def save_run(self, run: RunResult) -> str:
        self._runs[run.run_id] = run
        return run.run_id

    def get_run(self, run_id: str) -> RunResult | None:
        return self._runs.get(run_id)

    def list_turns(self, run_id: str) -> list[Turn]:
        run = self._runs.get(run_id)
        return list(run.turns) if run else []

    def list_verdicts(self, run_id: str) -> list[Verdict]:
        run = self._runs.get(run_id)
        return list(run.verdicts) if run else []

    def save_annotation(self, ann: Annotation) -> None:
        if not any(t.turn_id == ann.turn_id for run in self._runs.values() for t in run.turns):
            raise KeyError(ann.turn_id)
        self._annotations[ann.turn_id, ann.annotator] = ann

    def list_annotations(self, run_id: str | None = None) -> list[Annotation]:
        if run_id is None:
            return list(self._annotations.values())
        ids = {t.turn_id for t in self.list_turns(run_id)}
        return [a for a in self._annotations.values() if a.turn_id in ids]
