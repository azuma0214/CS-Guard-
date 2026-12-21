"""StorageAdapter 的記憶體版（Mock）。WP1 之後補 PostgreSQL 版，介面不變。"""
from __future__ import annotations

from ...models import Annotation, Order, PolicyClause, RunResult, Turn, Verdict


class MemoryStorageAdapter:
    def __init__(self, orders: dict[str, Order], policies: list[PolicyClause]):
        self._orders = orders
        self._policies = policies
        self._runs: dict[str, RunResult] = {}
        self._annotations: list[Annotation] = []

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
        self._annotations = [
            a for a in self._annotations if not (a.turn_id == ann.turn_id and a.annotator == ann.annotator)
        ]
        self._annotations.append(ann)

    def list_annotations(self, run_id: str | None = None) -> list[Annotation]:
        if run_id is None:
            return list(self._annotations)
        ids = {t.turn_id for t in self.list_turns(run_id)}
        return [a for a in self._annotations if a.turn_id in ids]
