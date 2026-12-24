"""Single background worker per API, with bounded admission and durable status."""
import logging
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing, contextmanager
from typing import Callable

from fastapi import HTTPException

from ..adapters.base import StorageAdapter
from ..adapters.storage.sqlite import SQLiteStorageAdapter
from ..core.runner import Runner
from ..models import RunConfig, RunResult

log = logging.getLogger("uvicorn.error")


@contextmanager
def worker_lock(storage):
    if not isinstance(storage, SQLiteStorageAdapter):
        yield
        return
    # Hold a lock on a separate SQLite file, never on the results database.
    # An OS process exit releases it, including on abnormal termination.
    lock = storage.path.with_name(storage.path.name + "-worker.sqlite")
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        try:
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise RuntimeError("無法鎖定背景任務，請確認每份 SQLite 只啟動一個 API 程序") from exc
        count = storage.recover_interrupted()
        if count:
            log.warning("Interrupted runs marked as error: %d", count)
        yield


class RunQueue:
    def __init__(self, storage: StorageAdapter, capacity: int):
        self.storage = storage
        self.slots = threading.BoundedSemaphore(capacity)
        self.pool = None

    @asynccontextmanager
    async def lifespan(self, app):
        with worker_lock(self.storage), ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="csguard"
        ) as pool:
            self.pool = pool
            try:
                yield
            finally:
                self.pool = None

    def submit(self, runner: Runner, config: RunConfig, total: int, reserve: Callable[[], None]) -> RunResult:
        pool = self.pool
        if pool is None:
            raise HTTPException(503, {"code": "worker_unavailable"})
        if not self.slots.acquire(blocking=False):
            raise HTTPException(429, {"code": "queue_full"}, headers={"Retry-After": "2"})
        try:
            reserve()
            job = RunResult(
                run_id=f"R-{uuid.uuid4().hex}", config=config, status="queued",
                summary={"total": total, "processed": 0, "progress_pct": 0, "errors": []},
            )
            self.storage.save_run(job)
            try:
                pool.submit(self._execute, job, runner)
            except RuntimeError:
                self._failed(job)
                raise HTTPException(503, {"code": "worker_unavailable"}) from None
            return job
        except Exception:
            self.slots.release()
            raise

    def _failed(self, job: RunResult) -> None:
        log.error("Background run failed: %s", job.run_id)
        self.storage.save_run(job.model_copy(update={
            "status": "error", "summary": {**job.summary, "error": "worker_failed"},
        }))

    def _execute(self, job: RunResult, runner: Runner) -> None:
        def checkpoint(summary: dict):
            nonlocal job
            job = job.model_copy(update={"status": "running", "summary": summary})
            self.storage.save_run(job)

        try:
            checkpoint(job.summary)
            runner.run(job.config, run_id=job.run_id, progress=checkpoint)
        except Exception:
            self._failed(job)
        finally:
            self.slots.release()
