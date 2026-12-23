import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.agent.http import HttpAgentAdapter
from app.adapters.agent.inprocess import InProcessAgentAdapter
from app.adapters.storage.sqlite import SQLiteStorageAdapter
from app.api.main import create_app
from app.core.runner import Runner
from app.models import Message, RunConfig, RunResult

POST = "/runs?background=true"
BODY = {"scenario_ids": ["SC-001", "SC-003"]}


def finish(client, location):
    for _ in range(200):
        response = client.get(location)
        assert response.status_code == 200
        run = response.json()
        if run["status"] in ("done", "error"):
            return run
        time.sleep(0.01)
    pytest.fail("background run did not terminate")


@pytest.mark.parametrize("sqlite", [False, True])
def test_background_progress_and_capacity(tmp_path, monkeypatch, api_headers, sqlite):
    if sqlite:
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'work.sqlite'}")
    monkeypatch.setenv("CSGUARD_QUEUE_CAPACITY", "2")
    monkeypatch.setenv("CSGUARD_RUNS_PER_DAY", "3")
    entered, release = threading.Event(), threading.Event()
    original = InProcessAgentAdapter.send

    def slow(self, session_id, *args):
        if session_id.endswith("SC-003"):
            entered.set()
            assert release.wait(5)
        return original(self, session_id, *args)

    monkeypatch.setattr(InProcessAgentAdapter, "send", slow)
    with TestClient(create_app()) as c:
        assert c.post(POST, json=BODY).status_code == 401
        c.headers.update(api_headers)
        first = c.post(POST, json=BODY)
        assert first.status_code == 202 and first.json()["status"] == "queued"
        url = first.headers["location"]
        try:
            assert entered.wait(3)
            active = c.get(url).json()
            assert active["status"] == "running"
            assert active["summary"] == {"progress_pct": 50, "processed": 1, "total": 2, "errors": []}
            second = c.post(POST, json=BODY)
            assert c.get(second.headers["location"]).json()["status"] == "queued"
            full = c.post(POST, json=BODY)
            assert full.status_code == 429 and full.json()["detail"]["code"] == "queue_full"
        finally:
            release.set()
        for location in (url, second.headers["location"]):
            run = finish(c, location)
            assert run["status"] == "done" and run["summary"]["progress_pct"] == 100
            assert len(run["turns"]) == 2
        assert c.post("/runs", json=BODY).status_code == 200
        assert c.post(POST, json=BODY).json()["detail"]["code"] == "daily_limit"
    if sqlite:
        with TestClient(create_app()) as c:
            assert c.get(url).json()["status"] == "done"


def test_partial_timeout_and_all_failed(api_headers, monkeypatch):
    original = InProcessAgentAdapter.send

    def timeout(self, session_id, burst, *args):
        if burst[0].text == "謝謝":
            raise httpx.ReadTimeout("sensitive failure details")
        return original(self, session_id, burst, *args)

    monkeypatch.setattr(InProcessAgentAdapter, "send", timeout)
    with TestClient(create_app(), headers=api_headers) as c:
        for ids in (["SC-042", "SC-001"], ["SC-042"]):
            submit = c.post(POST, json={"scenario_ids": ids})
            run = finish(c, submit.headers["location"])
            assert run["status"] == ("done" if len(ids) == 2 else "error")
            assert "sensitive" not in str(run)
            assert run["summary"]["errors"] == [
                {"position": 0, "scenario_id": "SC-042", "code": "timeout"}
            ]
            assert run["summary"]["progress_pct"] == 100
            assert run["summary"]["turns"] == len(ids) - 1 == len(run["retrieved"])
            assert all(t["scenario_id"] == "SC-001" for t in run["turns"])


def test_interrupted_jobs_on_restart(tmp_path, api_headers, monkeypatch):
    path = tmp_path / "restart.sqlite"
    db = SQLiteStorageAdapter({}, [], path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    for state in ("queued", "running", "done"):
        db.save_run(RunResult(run_id=state, config=RunConfig(), status=state, summary={"processed": 1}))
    with TestClient(create_app()) as c:
        for state in ("queued", "running"):
            run = c.get("/runs/" + state).json()
            assert run["status"] == "error"
            assert run["summary"] == {"processed": 1, "error": "interrupted"}
        assert c.get("/runs/done").json()["status"] == "done"
        with pytest.raises(RuntimeError, match="背景任務"):
            with TestClient(create_app()):
                pass


def test_worker_error_releases_slot(api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_QUEUE_CAPACITY", "1")

    def fail(*args, **kwargs):
        raise RuntimeError("confidential")

    monkeypatch.setattr(Runner, "run", fail)
    with TestClient(create_app(), headers=api_headers) as c:
        for _ in range(2):
            run = finish(c, c.post(POST, json=BODY).headers["location"])
            assert run["status"] == "error" and run["summary"]["error"] == "worker_failed"
            assert "confidential" not in str(run)


@pytest.mark.parametrize("status,attempts", [(503, 3), (429, 3), (400, 1), (httpx.ConnectTimeout, 3), (httpx.ReadTimeout, 1)])
def test_http_retry_budget(monkeypatch, status, attempts):
    calls = []

    def respond(request):
        calls.append(request)
        if not isinstance(status, int):
            raise status("timeout")
        return httpx.Response(status)

    monkeypatch.setattr("app.adapters.agent.http.time.sleep", lambda _: None)
    with httpx.Client(base_url="http://shopbot", transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
        agent = HttpAgentAdapter("http://shopbot")
        with pytest.raises(httpx.HTTPStatusError if isinstance(status, int) else status):
            agent.send("s", [Message(text="hello")], {}, {})
    assert len(calls) == attempts
