import pytest
from fastapi.testclient import TestClient

from app.adapters.storage.memory import MemoryStorageAdapter
from app.api.main import create_app
from app.config import load_scenarios
from app.core.judge import finalize
from app.core.reporter import build_report, summarize
from app.models import Annotation, RunConfig, RunResult, Turn, Verdict


@pytest.mark.parametrize("sqlite", [False, True])
def test_report_evidence_and_isolation(api_headers, tmp_path, monkeypatch, sqlite):
    if sqlite:
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'report.sqlite'}")
    with TestClient(create_app()) as client:
        assert client.get("/runs/unknown/report").status_code == 404
        for defects in ([], ["D1"]):
            run = client.post("/runs", headers=api_headers,
                              json={"scenario_ids": ["SC-001"], "defects": defects}).json()
            url = f"/runs/{run['run_id']}/report"
            report = client.get(url).json()
            assert report["turns"] == 1 and report["review_rate"] == 0
            if not defects:
                assert report["pass_rate"] == 1 and report["cases"] == []
                baseline = url
                continue
            assert report["fail_rate"] == 1 and report["failed"] == 1
            assert report["by_category"] == {"R2 遺漏訂單條件": 1}
            [case] = report["cases"]
            assert case["turn"] == run["turns"][0]
            assert case["verdict"] == run["verdicts"][0]
            assert case["verdict"]["citations"] and case["annotation_count"] == 0
            ann = {"turn_id": case["turn"]["turn_id"], "annotator": "F", "note": "private"}
            assert client.post("/annotations", headers=api_headers, json=ann).status_code == 200
            updated = client.get(url).json()
            assert updated["cases"][0]["annotation_count"] == 1
            assert "private" not in str(updated)
            assert client.get(baseline).json()["cases"] == []
    if sqlite:
        with TestClient(create_app()) as client:
            assert client.get(url).json() == updated


def test_review_risk_snapshot_and_partial_failure():
    scenarios = load_scenarios()
    expected = scenarios["SC-001"].steps[0].expected
    expected.labels = ["B2", "A1", "A2"]
    turns = [Turn(turn_id=str(i), run_id="r", scenario_id="SC-001", step_index=0,
                  reply_index=i, customer_burst=[], bot_reply="ok", bot_handoff=False)
             for i in range(3)]
    review = finalize(Verdict(turn_id="1", confidence=0.3), None, [])
    run = RunResult(run_id="r", config=RunConfig(), turns=turns, verdicts=[
        review, Verdict(turn_id="0"), Verdict(turn_id="2", verdict="fail", category="R2")])
    errors = [{"position": 1, "scenario_id": "SC-002", "code": "timeout"}]
    run.summary = {**summarize(run, scenarios), "errors": errors}
    expected.labels = ["A1"]
    report = build_report(run, scenarios, [Annotation(turn_id="1", annotator="F")])
    assert report.errors == errors and report.turns == 3
    assert report.pass_rate == report.fail_rate == report.review_rate == 0.3333
    assert report.review_turn_ids == ["1"]
    assert report.high_risk_turn_ids == ["1", "2"]
    assert report.cases[0].high_risk_labels == ["A2", "B2"]
    assert report.cases[0].turn.turn_id == "1" and report.cases[0].annotation_count == 1
    run.summary = {}  # Legacy runs have no classification snapshot.
    assert build_report(run, scenarios, []).high_risk_turn_ids == []
    expected.labels = []
    expected.intents = ["指定出貨時間"]
    assert build_report(run, scenarios, []).high_risk_turn_ids == ["1", "2"]


@pytest.mark.parametrize("status", ["queued", "running", "error"])
def test_unfinished_and_failed_runs(api_headers, monkeypatch, status):
    run = RunResult(run_id="r", config=RunConfig(), status=status, summary={"error": "interrupted"})
    monkeypatch.setattr(MemoryStorageAdapter, "get_run", lambda self, run_id: run)
    with TestClient(create_app()) as client:
        res = client.get("/runs/r/report")
    if status != "error":
        assert res.status_code == 409 and res.json()["detail"]["code"] == "run_in_progress"
    else:
        report = res.json()
        assert report["citation_counts"] == {"policy_clause": 0, "order_field": 0, "response_rule": 0}
        assert report["execution_error"] == "interrupted" and report["cases"] == []
        assert report["pass_rate"] is report["fail_rate"] is report["review_rate"] is None


def test_report_counts_each_citation_across_all_verdicts(monkeypatch):
    rule = {"type": "response_rule", "ref": "E2.必含"}
    turns = [Turn(turn_id=tid, run_id="r", scenario_id="SC-001", step_index=0,
                  reply_index=0, customer_burst=[], bot_reply="ok", bot_handoff=False)
             for tid in ("a", "b", "c")]
    run = RunResult(run_id="r", config=RunConfig(), turns=turns, verdicts=[
        Verdict(turn_id="a", citations=[rule]),
        Verdict(turn_id="b", verdict="fail", category="R2", citations=[
            {"type": "policy_clause", "ref": "SHIP-3.2"},
            {"type": "order_field", "ref": "ORD-1001.customer_requested_ship_date"}]),
        Verdict(turn_id="c", verdict="needs_review", citations=[rule]),
    ])
    monkeypatch.setattr(MemoryStorageAdapter, "get_run", lambda self, run_id: run)
    with TestClient(create_app()) as client:
        res = client.get("/runs/r/report")
    assert res.status_code == 200
    report = res.json()
    assert report["citation_counts"] == {"policy_clause": 1, "order_field": 1, "response_rule": 2}
    assert report["cases"][1]["verdict"]["citations"] == [rule]
