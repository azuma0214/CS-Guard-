"""File-backed storage. Each operation owns its connection, including in FastAPI workers."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ...models import AnnotationPage, RunListItem, RunPage, RunStatus, TurnDetail

from ...models import Annotation, Order, PolicyClause, RunResult, Scenario, Turn, Verdict


class SQLiteStorageAdapter:
    def __init__(self, orders: dict[str, Order], policies: list[PolicyClause], path: Path):
        self._orders = orders
        self._policies = policies
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.executescript("""
                BEGIN;
                CREATE TABLE IF NOT EXISTS scenario_overrides (
                    id TEXT PRIMARY KEY NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    metadata TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS turns (
                    turn_id TEXT PRIMARY KEY NOT NULL,
                    run_id TEXT NOT NULL REFERENCES runs(run_id),
                    position INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE(run_id, position)
                );
                CREATE TABLE IF NOT EXISTS verdicts (
                    turn_id TEXT PRIMARY KEY NOT NULL REFERENCES turns(turn_id),
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS annotations (
                    turn_id TEXT NOT NULL REFERENCES turns(turn_id),
                    annotator TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(turn_id, annotator)
                );
                COMMIT;
            """)

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db

    def scenario_overrides(self) -> dict[str, Scenario]:
        with self._connection() as db:
            return {key: Scenario.model_validate_json(payload) for key, payload in
                    db.execute("SELECT id, payload FROM scenario_overrides ORDER BY rowid")}

    def save_scenario(self, item: Scenario) -> None:
        with self._connection() as db:
            db.execute("INSERT INTO scenario_overrides(id, payload) VALUES (?, ?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (item.id, item.model_dump_json()))

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    def list_policies(self) -> list[PolicyClause]:
        return list(self._policies)

    def save_run(self, run: RunResult) -> str:
        ids = {t.turn_id for t in run.turns}
        if any(t.run_id != run.run_id for t in run.turns) or any(
            v.turn_id not in ids for v in run.verdicts
        ):
            raise ValueError("回合或評審不屬於本次執行")
        with self._connection() as db:
            cursor = db.execute(
                """INSERT INTO runs(run_id, metadata) VALUES (?, ?)
                   ON CONFLICT(run_id) DO UPDATE SET metadata=excluded.metadata
                   WHERE json_extract(runs.metadata, '$.status') IN ('queued','running')""",
                (run.run_id, run.model_dump_json(exclude={"turns", "verdicts"})),
            )
            if cursor.rowcount != 1:
                raise ValueError("不可覆寫已結束的執行紀錄")
            db.executemany(
                "INSERT INTO turns(turn_id, run_id, position, payload) VALUES (?, ?, ?, ?)",
                ((t.turn_id, run.run_id, i, t.model_dump_json()) for i, t in enumerate(run.turns)),
            )
            db.executemany(
                "INSERT INTO verdicts(turn_id, payload) VALUES (?, ?)",
                ((v.turn_id, v.model_dump_json()) for v in run.verdicts),
            )
        return run.run_id

    def recover_interrupted(self) -> int:
        """Run once at service startup while holding the worker lock."""
        with self._connection() as db:
            return db.execute(
                """UPDATE runs SET metadata=json_set(metadata, '$.status', 'error',
                    '$.summary.error', 'interrupted')
                   WHERE json_extract(metadata, '$.status') IN ('queued','running')"""
            ).rowcount

    def list_runs(self, status: RunStatus | None, offset: int, limit: int) -> RunPage:
        where = " WHERE json_extract(metadata, '$.status')=?" if status else ""
        args = (status,) if status else ()
        with self._connection() as db:
            db.execute("BEGIN")
            total = db.execute("SELECT count(*) FROM runs" + where, args).fetchone()[0]
            rows = db.execute("SELECT created_at,metadata FROM runs" + where +
                              " ORDER BY rowid DESC LIMIT ? OFFSET ?", (*args, limit, offset))
            items = [RunListItem.from_run(RunResult.model_validate_json(meta),
                                          datetime.fromisoformat(ts).replace(tzinfo=timezone.utc))
                     for ts, meta in rows]
        return RunPage(items=items, total=total, offset=offset, limit=limit)

    def annotation_page(self, run_id: str, offset: int, limit: int) -> AnnotationPage | None:
        with self._connection() as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
                return None
            source = " FROM annotations a JOIN turns t USING(turn_id) WHERE t.run_id=?"
            total = db.execute("SELECT count(*)" + source, (run_id,)).fetchone()[0]
            rows = db.execute("SELECT a.payload" + source + " ORDER BY a.rowid LIMIT ? OFFSET ?",
                              (run_id, limit, offset))
            items = [Annotation.model_validate_json(row[0]) for row in rows]
        return AnnotationPage(items=items, total=total, offset=offset, limit=limit)

    def turn_detail(self, turn_id: str) -> TurnDetail | None:
        with self._connection() as db:
            row = db.execute("""
                SELECT r.metadata, t.payload, v.payload,
                       (SELECT count(*) FROM annotations WHERE turn_id=t.turn_id)
                FROM turns t JOIN runs r USING(run_id) LEFT JOIN verdicts v USING(turn_id)
                WHERE t.turn_id=?""", (turn_id,)).fetchone()
        if not row:
            return None
        run = RunResult.model_validate_json(row[0])
        if row[2]:
            run.verdicts = [Verdict.model_validate_json(row[2])]
        return TurnDetail.from_run(run, Turn.model_validate_json(row[1]), row[3])

    def get_run(self, run_id: str) -> RunResult | None:
        with self._connection() as db:
            row = db.execute("SELECT metadata FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return None
        metadata = json.loads(row[0])
        if metadata["status"] in ("queued", "running"):
            return RunResult(**metadata)
        # Completed runs are immutable. Only annotations can change after commit.
        return RunResult(**metadata, turns=self.list_turns(run_id),
                         verdicts=self.list_verdicts(run_id))

    def list_turns(self, run_id: str) -> list[Turn]:
        with self._connection() as db:
            rows = db.execute("SELECT payload FROM turns WHERE run_id=? ORDER BY position", (run_id,))
            return [Turn.model_validate_json(row[0]) for row in rows]

    def list_verdicts(self, run_id: str) -> list[Verdict]:
        with self._connection() as db:
            rows = db.execute(
                "SELECT v.payload FROM verdicts v JOIN turns t USING(turn_id) "
                "WHERE t.run_id=? ORDER BY t.position", (run_id,),
            )
            return [Verdict.model_validate_json(row[0]) for row in rows]

    def save_annotation(self, ann: Annotation) -> None:
        with self._connection() as db:
            if not db.execute("SELECT 1 FROM turns WHERE turn_id=?", (ann.turn_id,)).fetchone():
                raise KeyError(ann.turn_id)
            db.execute(
                "INSERT INTO annotations(turn_id, annotator, payload) VALUES (?, ?, ?) "
                "ON CONFLICT(turn_id, annotator) DO UPDATE SET payload=excluded.payload",
                (ann.turn_id, ann.annotator, ann.model_dump_json()),
            )

    def list_annotations(self, run_id: str | None = None) -> list[Annotation]:
        with self._connection() as db:
            # Calibration uses the first annotator. Edits must preserve insertion order.
            rows = db.execute(
                "SELECT a.payload FROM annotations a JOIN turns t USING(turn_id) "
                "WHERE (? IS NULL OR t.run_id=?) ORDER BY a.rowid", (run_id, run_id),
            )
            return [Annotation.model_validate_json(row[0]) for row in rows]
