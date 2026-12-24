import secrets

import pytest


@pytest.fixture
def api_headers(monkeypatch):
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("CSGUARD_API_KEY", key)
    monkeypatch.setenv("DATABASE_URL", "memory")
    for name in ("CSGUARD_JUDGE_MODE", "AGENT_BASE_URL", "CSGUARD_MAX_SCENARIOS", "CSGUARD_WRITES_PER_MINUTE",
                 "CSGUARD_RUNS_PER_DAY"):
        monkeypatch.delenv(name, raising=False)
    return {"X-API-Key": key}
