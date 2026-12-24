"""StorageAdapter 的記憶體版（Mock）。"""
from __future__ import annotations

from datetime import datetime, timezone
from threading import RLock

from ...models import AnnotationPage, RunListItem, RunPage, RunStatus, TurnDetail
from ...models import Annotation, Order, PolicyClause, RunResult, Scenario, Turn, Verdict


class MemoryStorageAdapter:
    def __init__(self, orders: dict[str, Order], policies: list[PolicyClause]):
        self._orders = orders
        self._policies = policies
        self._overrides: dict[str, Scenario] = {}
        self._lock = RLock()
        self._created: dict[str, datetime] = {}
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
        with self._lock:
            self._created.setdefault(run.run_id, datetime.now(timezone.utc))
            self._runs[run.run_id] = run

    def list_runs(self, status: RunStatus | None, offset: int, limit: int) -> RunPage:
        with self._lock:
            rows = [r for r in reversed(self._runs.values()) if status is None or r.status == status]
            items = [RunListItem.from_run(r, self._created[r.run_id]) for r in rows[offset:offset + limit]]
        return RunPage(items=items, total=len(rows), offset=offset, limit=limit)

    def annotation_page(self, run_id: str, offset: int, limit: int) -> AnnotationPage | None:
        if run_id not in self._runs:
            return None
        rows = self.list_annotations(run_id)
        return AnnotationPage(items=rows[offset:offset + limit], total=len(rows), offset=offset, limit=limit)

    def turn_detail(self, turn_id: str) -> TurnDetail | None:
        with self._lock:
            for run in self._runs.values():
                for turn in run.turns:
                    if turn.turn_id == turn_id:
                        count = sum(tid == turn_id for tid, _ in self._annotations)
                        return TurnDetail.from_run(run, turn, count)
        return None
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
        with self._lock:
            if not any(t.turn_id == ann.turn_id for run in self._runs.values() for t in run.turns):
                raise KeyError(ann.turn_id)
            self._annotations[ann.turn_id, ann.annotator] = ann

    def list_annotations(self, run_id: str | None = None) -> list[Annotation]:
        with self._lock:
            if run_id is None:
                return list(self._annotations.values())
            ids = {t.turn_id for t in self.list_turns(run_id)}
            return [a for a in self._annotations.values() if a.turn_id in ids]
