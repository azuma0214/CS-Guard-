"""Internal frontend queries and offline fixtures for D."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.judge import RuleJudge
from app.models import AnnotationPage, RunPage, RunReport, RunResult, Scenario, TurnDetail


@pytest.fixture(params=["memory", "sqlite"])
def client(request, api_headers, monkeypatch, tmp_path):
    if request.param == "sqlite":
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'queries.sqlite'}")
    with TestClient(create_app(), headers=api_headers) as c:
        yield c


def run_one(c, defects=None):
    r = c.post("/runs", json={"scenario_ids": ["SC-001"], "defects": defects or []})
    assert r.status_code == 200
    return r.json()


def test_offline_scenario():
    path = Path(__file__).parents[1] / "docs" / "frontend-demo" / "scenarios.json"
    assert [Scenario.model_validate(row).id for row in json.loads(path.read_text(encoding="utf8"))] == ["SC-001"]


def test_pages_and_annotations(client):
    c = client
    assert c.get("/runs").json() == {"items": [], "offset": 0, "limit": 20, "total": 0}
    first, second = run_one(c), run_one(c, ["D1"])
    page = c.get("/runs?limit=1&status=done").json()
    assert page["total"] == 2 and len(page["items"]) == 1
    item = page["items"][0]
    assert item["run_id"] == second["run_id"] and item["created_at"].endswith("Z")
    assert item["progress_pct"] == 100 and "turns" not in item
    assert c.get("/runs?offset=1").json()["items"][0]["run_id"] == first["run_id"]
    assert c.get("/runs?offset=5").json()["total"] == 2
    assert c.get("/runs?status=queued").json()["items"] == []
    tid = second["turns"][0]["turn_id"]
    url = "/runs/" + second["run_id"] + "/annotations"
    assert c.get(url).json()["total"] == 0
    for name, note in [("a", "one"), ("b", "two"), ("a", "edit")]:
        assert c.post("/annotations", json={"turn_id": tid, "annotator": name, "note": note}).is_success
    assert c.get(url + "?limit=1").json()["items"][0]["note"] == "edit"
    assert c.get(url + "?offset=1").json()["items"][0]["annotator"] == "b"
    assert c.get("/runs/" + first["run_id"] + "/annotations").json()["total"] == 0
    detail = c.get("/turns/" + tid).json()
    assert detail["turn"] == second["turns"][0] and detail["annotation_count"] == 2
    assert detail["verdict"] == second["verdicts"][0] and detail["error"] is None
    assert detail["retrieved"] == second["retrieved"][tid]


def test_report_case_context(client):
    run = run_one(client, ["D1"])
    path = "/runs/" + run["run_id"]
    report = client.get(path + "/report").json()
    case, = report["cases"]
    tid = case["turn"]["turn_id"]
    url = "/turns/" + tid
    assert client.get(url, headers={"X-API-Key": "wrong"}).status_code == 401
    detail = client.get(url).json()
    assert detail["retrieval_mode"] == "all"
    assert report["judge_version"] == run["summary"]["judge_version"]
    ctx = detail["context"]
    assert set(ctx) == {"order", "received_at", "off_hours", "clauses"}
    assert ctx["order"]["estimated_ship_date"] == "2027-01-12"
    assert ctx["order"]["customer_requested_ship_date"] == "2027-01-20"
    assert ctx["received_at"] == client.get("/scenarios/SC-001").json()["received_at"]
    assert ctx["off_hours"] is False
    assert [c["clause_id"] for c in ctx["clauses"]] == detail["retrieved"]
    cited = {c["ref"] for c in case["verdict"]["citations"] if c["type"] == "policy_clause"}
    assert "SHIP-3.2" in cited and cited < set(detail["retrieved"])
    assert any(c["clause_id"] == "SHIP-3.2" and c["text"] for c in ctx["clauses"])
    assert "context" not in case and "blind_context" not in run["summary"]
    assert "blind_context" not in client.get(path).json()["summary"]
    assert "clauses" not in case and "order" not in case


def test_legacy_detail_without_snapshot(client):
    old = RunResult.model_validate(run_one(client))
    assert "blind_context" not in old.summary
    old.summary.pop("retrieval", None)
    detail = TurnDetail.from_run(old, old.turns[0], 0)
    assert detail.context is None and detail.retrieval_mode is None
    old.summary["retrieval"] = {"mode": "keyword"}
    assert TurnDetail.from_run(old, old.turns[0], 0).retrieval_mode == "keyword"


def test_validation_and_access(client):
    c = client
    for path in ["/runs", "/runs/missing/annotations", "/turns/missing"]:
        assert c.get(path, headers={"X-API-Key": "bad"}).status_code == 401
        if path != "/runs":
            assert c.get(path).status_code == 404
    for query in ["limit=0", "limit=101", "offset=-1", "offset=99999999999999999999", "status=bad"]:
        assert c.get("/runs?" + query).status_code == 422
    run = run_one(c)
    for path in ["/runs", "/runs/" + run["run_id"] + "/annotations", "/turns/" + run["turns"][0]["turn_id"]]:
        assert c.get(path).headers["cache-control"] == "no-store"


def test_failed_turn(client):
    with patch.object(RuleJudge, "evaluate", side_effect=TimeoutError("private")):
        run = run_one(client)
    detail = client.get("/turns/" + run["turns"][0]["turn_id"]).json()
    assert detail["verdict"] is None and detail["error"]["code"] == "timeout"
    assert detail["context"]["order"]["order_id"] == "ORD-1001"
    assert "private" not in str(detail)
    assert client.get("/runs?status=error").json()["items"][0]["error_count"] == 1


def test_missing_service_key(monkeypatch, api_headers):
    monkeypatch.delenv("CSGUARD_API_KEY")
    with TestClient(create_app()) as c:
        for path in ("/runs", "/turns/unknown", "/runs/unknown/annotations"):
            assert c.get(path).status_code == 503


def test_history_during_background_job(client):
    import threading
    from app.adapters.agent.inprocess import InProcessAgentAdapter

    original = InProcessAgentAdapter.send
    entered, release = threading.Event(), threading.Event()

    def wait_for_release(self, *args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(self, *args, **kwargs)

    with patch.object(InProcessAgentAdapter, "send", wait_for_release):
        try:
            job = client.post("/runs?background=true", json={"scenario_ids": ["SC-001"]})
            assert job.status_code == 202 and entered.wait(5)
            active = client.get("/runs?status=running").json()["items"][0]
            assert active["run_id"] == job.json()["run_id"]
            assert active["processed"] == 0 and active["total"] == 1
            assert client.get(job.headers["location"] + "/report").status_code == 409
        finally:
            release.set()


def test_restart_and_no_write_charge(api_headers, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'persist.sqlite'}")
    monkeypatch.setenv("CSGUARD_WRITES_PER_MINUTE", "1")
    with TestClient(create_app(), headers=api_headers) as c:
        assert c.get("/runs").is_success
        run = run_one(c)
        item = c.get("/runs").json()["items"][0]
        url = "/turns/" + run["turns"][0]["turn_id"]
        snapshot = c.get(url).json()["context"]
        assert snapshot["order"] and snapshot["clauses"]
    with patch("app.api.main.load_orders", return_value={}), patch("app.api.main.load_policies", return_value=[]):
        with TestClient(create_app(), headers=api_headers) as c:
            assert c.get("/runs").json()["items"] == [item]
            detail = c.get(url).json()
            assert detail["turn"]["run_id"] == run["run_id"]
            assert detail["context"] == snapshot


@pytest.mark.parametrize("name", ["pass", "fail", "needs_review", "error"])
def test_fixture(name):
    raw = (Path(__file__).parents[1] / "docs" / "frontend-demo" / (name + ".json")).read_text(encoding="utf8")
    fixture = json.loads(raw)
    assert fixture["demo"] and "EV-" not in raw and "X-API-Key" not in raw
    run = RunResult.model_validate(fixture["run"])
    report = RunReport.model_validate(fixture["report"])
    detail = TurnDetail.model_validate(fixture["detail"])
    assert detail.context and detail.context.order.order_id == "ORD-1001"
    assert [c.clause_id for c in detail.context.clauses] == detail.retrieved
    page = RunPage.model_validate(fixture["history"])
    annotations = AnnotationPage.model_validate(fixture["annotations"])
    assert run.run_id == detail.turn.run_id == report.run_id == page.items[0].run_id
    assert detail.turn == run.turns[0] and detail.annotation_count == annotations.total
    if name == "error":
        assert run.status == "error" and detail.verdict is None and report.pass_rate is None
    else:
        assert detail.verdict.verdict == name and report.turns == 1
