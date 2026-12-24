from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.judge import RuleJudge
from app.adapters.storage.memory import MemoryStorageAdapter
from app.models import RunResult, RunConfig


@pytest.fixture(params=["memory", "sqlite"])
def client(request, api_headers, monkeypatch, tmp_path):
    if request.param == "sqlite":
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'blind.sqlite'}")
    with TestClient(create_app(), headers=api_headers) as c:
        yield c


def batch(c):
    run = c.post("/runs", json={"scenario_ids": ["SC-001", "SC-001"], "defects": ["D1"]}).json()
    return run, "/runs/" + run["run_id"] + "/blind"


def test_blind_round_trip(client):
    run, url = batch(client)
    assert run["summary"]["defect_targets"] and run["verdicts"]
    response = client.get(url)
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    assert set(page) == {"items", "total", "offset", "limit"}
    assert page["total"] == len(run["turns"]) == 2
    first, second = page["items"]
    assert [first["conversation"], second["conversation"]] == [1, 2]
    assert first["blind_id"] != second["blind_id"]
    assert client.get(url + "?offset=1&limit=1").json()["items"] == [second]
    for item, turn in zip(page["items"], run["turns"]):
        assert set(item) == {"blind_id", "conversation", "step_index", "reply_index",
                             "customer_burst", "bot_reply", "bot_handoff", "replies_in_step"}
        assert item["bot_reply"] == turn["bot_reply"]
        assert item["customer_burst"] == turn["customer_burst"]
        assert set(item["customer_burst"][0]) == {"text", "type", "marker", "sent_at_ms"}
        for value in (turn["turn_id"], run["run_id"], turn["scenario_id"]):
            assert value not in response.text
    payload = {"blind_id": first["blind_id"], "annotator": "alice", "category": "N", "note": "hidden"}
    post = url + "/annotations"
    for who, category in [("alice", "R1"), ("bob", "R2"), ("alice", "N")]:
        saved = client.post(post, json=dict(payload, annotator=who, category=category))
        assert saved.json() == {"ok": True}
        assert saved.headers["cache-control"] == "no-store"
        assert client.get(url).json() == page
    rows = client.get(url.removesuffix("/blind") + "/annotations").json()["items"]
    assert [(r["annotator"], r["category"]) for r in rows] == [("alice", "N"), ("bob", "R2")]
    assert all(r["turn_id"] == run["turns"][0]["turn_id"] for r in rows)
    _, other = batch(client)
    assert client.post(other + "/annotations", json=payload).status_code == 404
    for invalid in ({"turn_id": "raw"}, {"blind_id": "bad"}, {"annotator": " "}, {"category": "D1"}):
        assert client.post(post, json=payload | invalid).status_code == 422


def test_blind_access_and_ungraded(client):
    with patch.object(RuleJudge, "evaluate", side_effect=TimeoutError("private")):
        run, url = batch(client)
    assert not run["verdicts"]
    page = client.get(url).json()
    assert len(page["items"]) == 2 and "error" not in str(page)
    bad = {"X-API-Key": "bad"}
    assert client.get(url, headers=bad).status_code == 401
    payload = {"blind_id": page["items"][0]["blind_id"], "annotator": "a", "category": "N"}
    assert client.post(url + "/annotations", headers=bad, json=payload).status_code == 401
    assert client.get("/runs/missing/blind").status_code == 404
    assert client.get(url + "?limit=101").status_code == 422
    assert client.post(url + "/annotations", json=payload).status_code == 200


@pytest.mark.parametrize("status", ["queued", "running"])
def test_blind_pending(api_headers, status):
    run = RunResult(run_id="task", config=RunConfig(), status=status)
    with TestClient(create_app(), headers=api_headers) as c, patch.object(
            MemoryStorageAdapter, "get_run", return_value=run):
        assert c.get("/runs/task/blind").status_code == 409
        payload = {"blind_id": "a" * 64, "annotator": "a", "category": "N"}
        assert c.post("/runs/task/blind/annotations", json=payload).status_code == 409
