import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api import guard
from app.api.main import create_app

RUN = {"scenario_ids": ["SC-001"]}


@pytest.mark.parametrize("url,body", [
    ("/runs", RUN), ("/annotations", {"turn_id": "missing", "annotator": "F"}),
])
def test_write_auth_required(api_headers, monkeypatch, url, body):
    with TestClient(create_app()) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/scenarios").status_code == 200
        assert c.post(url, json=body).status_code == 401
        assert c.post(url, json=body, headers={"X-API-Key": "invalid"}).status_code == 401
        schema = c.get("/openapi.json")
        assert api_headers["X-API-Key"] not in schema.text
        assert schema.json()["paths"][url]["post"]["security"] == [{"CSGuardKey": []}]
    monkeypatch.delenv("CSGUARD_API_KEY")
    with TestClient(create_app()) as c:
        assert c.post(url, json=body, headers=api_headers).status_code == 503
        assert c.get("/health").status_code == 200


def test_default_batch_limit(api_headers):
    with TestClient(create_app(), headers=api_headers) as client:
        response = client.post("/runs", json={"scenario_ids": ["SC-001"] * 100})
        assert response.status_code == 200
        assert len(response.json()["turns"]) == 100
        rejected = client.post("/runs", json={"scenario_ids": ["SC-001"] * 101})
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == "batch_limit"


def test_batch_charges_actual_scenarios(api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_MAX_SCENARIOS", "2")
    monkeypatch.setenv("CSGUARD_RUNS_PER_DAY", "1")
    with TestClient(create_app(), headers=api_headers) as c:
        for body in ({}, {"scenario_ids": None}, {"scenario_ids": []},
                     {"scenario_ids": ["SC-001"] * 3}):
            response = c.post("/runs", json=body)
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "batch_limit"
        assert c.post("/runs", json={"scenario_ids": ["unknown"]}).status_code == 422
        result = c.post("/runs", json={"scenario_ids": ["SC-001"] * 2})
        assert len(result.json()["turns"]) == 2


def test_shared_minute_limit(api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_WRITES_PER_MINUTE", "1")
    with TestClient(create_app()) as c:
        assert c.post("/runs", json=RUN).status_code == 401
        run = c.post("/runs", json=RUN, headers=api_headers).json()
        ann = {"turn_id": run["turns"][0]["turn_id"], "annotator": "F"}
        limited = c.post("/annotations", json=ann, headers=api_headers)
        assert limited.status_code == 429
        assert limited.json()["detail"]["code"] == "minute_limit"
        assert 1 <= int(limited.headers["Retry-After"]) <= 60
        assert c.get("/runs/" + run["run_id"]).status_code == 200


def test_sqlite_daily_quota_survives_restart(tmp_path, api_headers, monkeypatch):
    path = tmp_path / "quota.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    monkeypatch.setenv("CSGUARD_RUNS_PER_DAY", "1")
    with TestClient(create_app(), headers=api_headers) as c:
        result = c.post("/runs", json=RUN).json()
    with TestClient(create_app(), headers=api_headers) as c:
        denied = c.post("/runs", json=RUN)
        assert denied.status_code == 429
        assert denied.json()["detail"]["code"] == "daily_limit"
        assert 1 <= int(denied.headers["Retry-After"]) <= 86400
        ann = {"turn_id": result["turns"][0]["turn_id"], "annotator": "D"}
        assert c.post("/annotations", json=ann).status_code == 200
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT operation, scenarios FROM api_usage ORDER BY rowid").fetchall() == [
            ("run", 1), ("annotation", 0)
        ]
        assert db.execute("SELECT count(*) FROM runs").fetchone()[0] == 1


def test_daily_boundary_and_sliding_minute(monkeypatch, api_headers):
    monkeypatch.setenv("CSGUARD_RUNS_PER_DAY", "1")
    monkeypatch.setenv("CSGUARD_WRITES_PER_MINUTE", "2")
    limits = guard.WriteGuard(None)
    now = 16 * 3600 - 1  # Taipei 23:59:59
    monkeypatch.setattr(guard, "clock", lambda: now)
    limits.reserve("run", 2)
    with pytest.raises(HTTPException) as error:
        limits.reserve("run", 2)
    assert error.value.headers["Retry-After"] == "1"
    now += 1
    limits.reserve("run", 1)
    with pytest.raises(HTTPException) as error:
        limits.reserve("annotation")
    assert error.value.headers["Retry-After"] == "59"
    now += 59
    limits.reserve("annotation")


def test_parallel_quota_reservations(tmp_path, api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_RUNS_PER_DAY", "2")
    guards = [guard.WriteGuard(tmp_path / "shared.sqlite") for _ in range(4)]

    def admit(instance):
        try:
            instance.reserve("run", 1)
            return 200
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(admit, guards))
    assert sorted(responses) == [200, 200, 429, 429]


@pytest.mark.parametrize("value", ["0", "-1", "invalid"])
def test_invalid_limits_are_rejected(api_headers, monkeypatch, value):
    monkeypatch.setenv("CSGUARD_MAX_SCENARIOS", value)
    with pytest.raises(ValueError):
        create_app()
