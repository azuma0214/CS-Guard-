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
                             "customer_burst", "bot_reply", "bot_handoff", "replies_in_step",
                             "order", "received_at", "off_hours", "clauses"}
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


def test_blind_context_snapshot(client):
    seed = client.get("/scenarios/SC-001").json()
    original_time = seed["received_at"]
    seed.pop("id")
    when = "2026-12-25T01:02:03+08:00"
    seed.update(received_at=when, off_hours=True, title="hidden-title")
    made = client.post("/scenarios", json=seed)
    assert made.status_code == 201
    sid = made.json()["id"]
    run = client.post("/runs", json={"scenario_ids": [sid, "SC-001"]}).json()
    url = "/runs/" + run["run_id"] + "/blind"
    before = client.get(url).json()
    first, second = before["items"]
    assert first["received_at"] == when and first["off_hours"] is True
    assert second["received_at"] == original_time and second["off_hours"] is False
    assert "hidden-title" not in str(before)
    order = first["order"]
    assert set(order) == {"order_id", "items", "estimated_ship_date", "customer_requested_ship_date",
                          "status", "defect_claim", "defective_qty"}
    assert order["order_id"] == "ORD-1001" and order["customer_requested_ship_date"] == "2027-01-20"
    assert not run["verdicts"][1]["citations"]
    for turn, item in zip(run["turns"], before["items"]):
        clauses = item["clauses"]
        assert clauses and [x["clause_id"] for x in clauses] == run["retrieved"][turn["turn_id"]]
        assert all(set(x) == {"clause_id", "title", "text"} and x["text"] for x in clauses)
    assert client.get(url + "?offset=1&limit=1").json()["items"] == [second]
    path = "/scenarios/" + sid
    changed = dict(seed, received_at=None, off_hours=False, order_ref=None)
    assert client.put(path, headers={"If-Match": client.get(path).headers["etag"]},
                      json=changed).status_code == 200
    assert client.get(url).json() == before
    for turn, saved in zip(run["turns"], before["items"]):
        detail = client.get("/turns/" + turn["turn_id"]).json()
        assert detail["context"] == {k: saved[k] for k in ("order", "received_at", "off_hours", "clauses")}
    with patch("app.core.rag.retriever.AllClausesRetriever.search", return_value=[]):
        fresh = client.post("/runs", json={"scenario_ids": [sid]}).json()
    item = client.get("/runs/" + fresh["run_id"] + "/blind").json()["items"][0]
    assert item["received_at"] is None
    assert item["order"] is None and item["clauses"] == [] and item["off_hours"] is False
    assert client.get("/turns/" + fresh["turns"][0]["turn_id"]).json()["context"] == {
        "order": None, "received_at": None, "off_hours": False, "clauses": [],
    }


def test_blind_legacy_run(api_headers):
    with TestClient(create_app(), headers=api_headers) as c:
        raw, url = batch(c)
        old = RunResult.model_validate(raw)
        assert "blind_context" not in old.summary
        assert "blind_context" not in c.get(url.removesuffix("/blind")).json()["summary"]
        with patch.object(MemoryStorageAdapter, "get_run", return_value=old):
            item = c.get(url).json()["items"][0]
        assert item["order"] is item["received_at"] is item["off_hours"] is None
        assert item["clauses"] == []


def test_blind_snapshot_restart(api_headers, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'context.sqlite'}")
    with TestClient(create_app(), headers=api_headers) as c:
        with patch.object(RuleJudge, "evaluate", side_effect=TimeoutError("private")):
            run, url = batch(c)
        assert not run["verdicts"]
        before = c.get(url).json()
        assert all(item["order"] and item["clauses"] for item in before["items"])
    with patch("app.api.main.load_orders", return_value={}), patch("app.api.main.load_policies", return_value=[]):
        with TestClient(create_app(), headers=api_headers) as restarted:
            assert restarted.get(url).json() == before
