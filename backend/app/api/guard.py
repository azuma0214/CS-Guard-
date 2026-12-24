"""Admission control for CS-Guard writes. Counters measure runs, not LLM calls."""
import hmac
import logging
import math
import os
import secrets
import sqlite3
import threading
from time import time as clock
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

header = APIKeyHeader(name="X-API-Key", scheme_name="CSGuardKey", auto_error=False)
log = logging.getLogger("uvicorn.error")
DAY = 86400
TAIPEI_OFFSET = 8 * 3600


def positive_limit(name: str, default: int) -> int:
    value = int(os.environ.get(name, default))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


class WriteGuard:
    def __init__(self, path: Path | None):
        self._key = os.environ.get("CSGUARD_API_KEY", "").strip().encode()
        self.batch = positive_limit("CSGUARD_MAX_SCENARIOS", 100)
        self.minute = positive_limit("CSGUARD_WRITES_PER_MINUTE", 60)
        self.daily = positive_limit("CSGUARD_RUNS_PER_DAY", 100)
        self._path = path
        self._lock = threading.Lock()
        self._memory = None if path else sqlite3.connect(":memory:", check_same_thread=False)
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS api_usage (
                    started REAL NOT NULL,
                    operation TEXT NOT NULL,
                    scenarios INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS api_usage_started ON api_usage(started);
            """)

    @contextmanager
    def _connection(self):
        # Memory mode shares one connection across FastAPI worker threads.
        with self._lock:
            db = self._memory if self._memory is not None else sqlite3.connect(self._path, timeout=5)
            try:
                with db:
                    yield db
            finally:
                if self._memory is None:
                    db.close()

    def authorize(self, key: str | None = Security(header)) -> None:
        if not self._key:
            log.warning("CS-Guard write denied: writes_disabled")
            raise HTTPException(503, {"code": "writes_disabled", "message": "未設定服務金鑰，僅供查詢"})
        if not key or not secrets.compare_digest(key.encode(), self._key):
            log.warning("CS-Guard write denied: unauthorized")
            raise HTTPException(401, {"code": "unauthorized", "message": "需要有效的 API 金鑰"},
                                headers={"WWW-Authenticate": "APIKey"})

    def blind_id(self, run_id: str, turn_id: str) -> str:
        # Raw turn identifiers embed both the run and the scenario.
        return hmac.digest(self._key, f"blind-v1\0{run_id}\0{turn_id}".encode(), "sha256").hex()

    def reserve(self, operation: str, scenarios: int = 0) -> None:
        # Reserve before dispatch. A failed run may already have consumed model quota.
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = clock()
            midnight = (now + TAIPEI_OFFSET) // DAY * DAY - TAIPEI_OFFSET
            db.execute("DELETE FROM api_usage WHERE started < ?", (now - 30 * DAY,))
            count, oldest = db.execute(
                "SELECT count(*), min(started) FROM api_usage WHERE started > ?", (now - 60,)
            ).fetchone()
            if count >= self.minute:
                self._reject("minute_limit", oldest + 60 - now)
            if operation == "run":
                runs = db.execute(
                    "SELECT count(*) FROM api_usage WHERE started >= ? AND operation='run'",
                    (midnight,),
                ).fetchone()[0]
                if runs >= self.daily:
                    self._reject("daily_limit", midnight + DAY - now)
            db.execute("INSERT INTO api_usage VALUES (?, ?, ?)", (now, operation, scenarios))
        log.info("CS-Guard admitted operation=%s scenarios=%d", operation, scenarios)

    @staticmethod
    def _reject(code: str, wait: float) -> None:
        log.warning("CS-Guard write denied: %s", code)
        raise HTTPException(429, {"code": code, "message": "已達用量上限，請稍後再試"},
                            headers={"Retry-After": str(max(1, math.ceil(wait)))})
