import csv
import io
import json
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.judge import RuleJudge
from app.models import Annotation, RunResult
from eval.evaluation import agreement, evaluate_run, rate
from eval.export_csv import export_csv


def submit(c, n=1, defects=None):
    response = c.post("/runs", json={"scenario_ids": ["SC-001"] * n, "defects": defects or []})
    assert response.status_code == 200
    return response.json()


def path(run):
    return "/runs/" + run["run_id"]


def test_wilson_and_agreement():
    assert rate(31, 36).ci95 == pytest.approx((0.7134, 0.9392), abs=0.001)
    assert rate(0, 0).rate is None and rate(0, 0).ci95 is None
    assert rate(0, 5).ci95[0] == 0 and rate(5, 5).ci95[1] == 1
    assert agreement([("N", "N")]).kappa is None
    result = agreement([("N","N")]*4 + [("N","R2"), ("R2","N")] + [("R2","R2")]*4)
    assert result.kappa == 0.6 and result.agreement.rate == 0.8
    assert result.kappa_ci95[0] < 0.6 < result.kappa_ci95[1]


@pytest.mark.parametrize("route", ["evaluation", "export"])
def test_internal_only(api_headers, route):
    url = "/runs/unknown/" + route
    with TestClient(create_app()) as c:
        assert c.get(url).status_code == 401
        assert c.get(url, headers=api_headers).status_code == 404


def test_running_run_is_not_exported(api_headers):
    import threading
    from app.adapters.agent.inprocess import InProcessAgentAdapter

    entered, release = threading.Event(), threading.Event()
    original = InProcessAgentAdapter.send

    def waiting(self, *args):
        entered.set()
        assert release.wait(10)
        return original(self, *args)

    with patch.object(InProcessAgentAdapter, "send", waiting), TestClient(create_app(), headers=api_headers) as c:
        try:
            job = c.post("/runs?background=true", json={"scenario_ids": ["SC-001"]})
            assert job.status_code == 202 and entered.wait(5)
            for route in ("export", "evaluation"):
                assert c.get(job.headers["location"] + "/" + route).status_code == 409
        finally:
            release.set()


def test_injection_and_review(api_headers, monkeypatch):
    with TestClient(create_app(), headers=api_headers) as c:
        small = c.get(path(submit(c, 3, ["D1"])) + "/evaluation").json()
        assert small["detection"] == {"hits": 3, "n": 3, "rate": None, "ci95": None}
        assert small["by_defect"]["D1"] == small["detection"]
        assert small["false_positive"] is None
        run = submit(c, 4, ["D1"])
        assert c.get(path(run)+"/evaluation").json()["detection"]["rate"] == 1
        old = RunResult.model_validate(run)
        del old.summary["defect_targets"]
        assert evaluate_run(old, []).detection is None
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "mock")
    with TestClient(create_app(), headers=api_headers) as c:
        run = submit(c, 4, ["D1"])
        ev = c.get(path(run) + "/evaluation").json()
        assert ev["review"]["rate"] == 1 and ev["detection"]["hits"] == 0


def test_adjudication_and_denominators(api_headers):
    with TestClient(create_app(), headers=api_headers) as c:
        run = submit(c, 4)
        url = path(run) + "/evaluation"
        assert c.get(url).json()["false_positive"]["n"] == 0
        for i, turn in enumerate(run["turns"]):
            for name, cats in [("a", ["N","N","R2","N"]), ("b", ["N","R2","R2"])]:
                if i < len(cats):
                    assert c.post("/annotations", json={"turn_id": turn["turn_id"], "annotator": name,
                                                       "category": cats[i]}).is_success
        before = c.get(url).json()
        assert before["human_vs_human"]["kappa"] == 0.4
        assert before["human_by_field"]["should_handoff"]["agreement"]["n"] == 3
        assert before["human_by_field"]["primary_label"]["agreement"]["n"] == 0
        assert before["unresolved"] == 2 and before["false_positive"]["n"] == 1
        c.post("/annotations", json={"turn_id": run["turns"][1]["turn_id"], "annotator":"judge3",
                                     "category":"N"}).raise_for_status()
        assert c.get(url).status_code == 422
        after = c.get(url+"?annotator_a=a&annotator_b=b&adjudicator=judge3").json()
        assert after["human_vs_human"] == before["human_vs_human"]
        assert after["false_positive"]["n"] == 2 and after["unresolved"] == 1
        assert after["detection"] is None
        for q in ("annotator_a=a", "annotator_a=a&annotator_b=a", "annotator_a=a&annotator_b=b&adjudicator=b"):
            assert c.get(url+"?"+q).status_code == 422
        result = RunResult.model_validate(run)
        result.verdicts[0].verdict = "fail"
        result.verdicts[0].secondary = ["R3"]
        anns = [Annotation(turn_id=result.turns[0].turn_id, annotator=a, should_handoff=True,
                           category="R3") for a in ("a", "b")]
        assert evaluate_run(result, anns).missed_handoff_recall.rate == 1


def test_csv_and_failed_turn(api_headers):
    with TestClient(create_app(), headers=api_headers) as c:
        with patch.object(RuleJudge, "evaluate", side_effect=TimeoutError("secret")):
            run = submit(c)
        url = path(run)
        ev = c.get(url + "/evaluation").json()
        assert ev["errors"] == 1 and ev["graded"] == 0 and ev["review"]["rate"] is None
        for name in ["a","b"]:
            c.post("/annotations", json={"turn_id":run["turns"][0]["turn_id"],
                                         "annotator":name, "note":"測試,換行\n\"引用\""}).raise_for_status()
        response = c.get(url + "/export")
        assert response.headers["content-type"].startswith("text/csv")
        assert response.headers["cache-control"] == "no-store"
        assert response.content.startswith(b"\xef\xbb\xbf")
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert len(rows) == 1 and rows[0]["error_code"] == "timeout" and not rows[0]["verdict"]
        assert len(json.loads(rows[0]["annotations"])) == 2
        assert "secret" not in response.text
        result = RunResult.model_validate(run)
        result.turns[0].bot_reply = "  =SUM(1,2)"
        assert "'  =SUM" in export_csv(result, []).decode("utf-8-sig")


def test_usage_survives_restart(api_headers, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'eval.sqlite'}")
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    monkeypatch.setenv("LLM_INPUT_USD_PER_MILLION", "2")
    monkeypatch.setenv("LLM_OUTPUT_USD_PER_MILLION", "5")
    adapter = Mock(model="configured")
    adapter.complete.return_value = {"model":"version-2", "usage":{"in":100, "out":30},
                                     "parsed":None, "text":"private"}
    monkeypatch.setattr("app.api.main.make_llm", lambda: adapter)
    with TestClient(create_app(), headers=api_headers) as c:
        run = submit(c, 2)
        assert submit(c)["summary"]["usage"]["call_count"] == 1
    monkeypatch.delenv("LLM_INPUT_USD_PER_MILLION")
    with TestClient(create_app(), headers=api_headers) as c:
        ev = c.get(path(run)+"/evaluation").json()
        info = ev["usage"]
        assert info["input_tokens"] == 200 and info["output_tokens"] == 60
        assert info["estimated_usd"] == pytest.approx(0.0007)
        assert info["calls"][0]["model_version"] == "version-2"
        assert info["calls"][0]["model"] == "configured"
        assert ev["judge_version"].startswith("llm-judge-v1+") and ev["retrieval"]["label"] == "全部條文"
        assert "private" not in json.dumps(info)
        assert submit(c)["summary"]["usage"]["estimated_usd"] is None
