"""Exercise the actual API without credentials or external model calls."""
import json
import time
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.config import load_scenarios
from app.models import RunResult
from eval.metrics import detection_rate


PASS = {"parsed": {"category": "N", "verdict": "pass", "reason": "ok",
                   "confidence": 1.0, "citations": []}}
BODY = {"scenario_ids": ["SC-014"]}


def test_mode_config(api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "unknown")
    with pytest.raises(ValueError, match="CSGUARD_JUDGE_MODE"):
        create_app()
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "")
    with TestClient(create_app(), headers=api_headers) as c:
        r = c.post("/runs", json=BODY)
        assert r.status_code == 503 and r.json()["detail"]["code"] == "judge_unavailable"
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "mock")
    with TestClient(create_app(), headers=api_headers) as c:
        result = c.post("/runs", json=BODY).json()
        assert result["summary"]["needs_review"] == 2
        assert {v["judge_version"] for v in result["verdicts"]} == {"mock-llm-v1"}


@pytest.mark.parametrize("failed", [0, 1])
def test_timeout_isolated_and_persisted(api_headers, monkeypatch, tmp_path, failed):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    llm = Mock()
    monkeypatch.setattr("app.api.main.make_llm", lambda: llm)
    attempts = [httpx.ReadTimeout("private payload")]
    llm.complete.side_effect = attempts + [PASS] if failed == 0 else [PASS] + attempts
    with TestClient(create_app(), headers=api_headers) as c:
        r = c.post("/runs", json={**BODY, "defects": ["D1"]})
        assert r.status_code == 200
        url = "/runs/" + r.json()["run_id"]
    with TestClient(create_app(), headers=api_headers) as c:
        run = c.get(url).json()
        report = c.get(url + "/report").json()
    assert run["status"] == "done" and len(run["turns"]) == 2
    assert "private payload" not in str(run)
    assert len(run["verdicts"]) == report["turns"] == report["passed"] == 1
    assert run["verdicts"][0]["turn_id"] == run["turns"][1 - failed]["turn_id"]
    assert report["errors"] == [{"position": 0, "scenario_id": "SC-014", "stage": "judge",
                                 "turn_id": run["turns"][failed]["turn_id"],
                                 "status": "error", "code": "timeout"}]
    assert llm.complete.call_count == 2
    assert len(json.loads(llm.complete.call_args.args[0][1]["content"])["history"]) == 1
    scenarios = load_scenarios()
    scenarios["SC-014"].targets_defects = ["D1"]
    scenarios["SC-014"].target_steps = None
    assert detection_rate(RunResult(**run), scenarios, "D1")["turns"] == 1


@pytest.mark.parametrize("status, calls, code", [(429, 1, "rate_limit"), (400, 1, "judge_error")])
def test_all_failed(api_headers, monkeypatch, status, calls, code):
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    llm = Mock()
    monkeypatch.setattr("app.api.main.make_llm", lambda: llm)
    llm.complete.side_effect = httpx.HTTPStatusError(
        "private payload", request=httpx.Request("POST", "https://example.invalid"),
        response=httpx.Response(status))
    with TestClient(create_app(), headers=api_headers) as c:
        run = c.post("/runs", json=BODY).json()
        report = c.get("/runs/" + run["run_id"] + "/report").json()
    assert llm.complete.call_count == 2 * calls
    assert run["status"] == "error" and len(run["turns"]) == 2
    assert report["turns"] == 0 and report["pass_rate"] is None
    assert [e["code"] for e in report["errors"]] == [code, code]


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    from app.adapters.llm import factory

    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "offline-test")
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "10")
    monkeypatch.setenv("LLM_USAGE_FILE", str(tmp_path / "usage.json"))
    handler = Mock()
    adapter = factory.GeminiLLMAdapter
    with httpx.Client(base_url="https://example.invalid", transport=httpx.MockTransport(handler)) as client:
        def offline_adapter(*args, **kwargs):
            return adapter(*args, **kwargs, client=client, sleep=lambda _: None)
        monkeypatch.setattr(factory, "GeminiLLMAdapter", offline_adapter)
        yield handler


@pytest.mark.parametrize("failure, code", [(httpx.ReadTimeout("timeout"), "timeout"),
                                           (httpx.Response(429), "rate_limit")])
def test_only_adapter_retries(api_headers, gemini, failure, code):
    gemini.side_effect = [failure] * 3
    with TestClient(create_app(), headers=api_headers) as c:
        run = c.post("/runs", json={"scenario_ids": ["SC-001"]}).json()
    assert gemini.call_count == 3
    usage = run["summary"]["usage"]
    assert usage["call_count"] == 1 and usage["http_attempts"] == 3
    assert usage["unknown_usage"] == 1 and usage["estimated_usd"] is None
    assert run["status"] == "error" and run["summary"]["errors"][0]["code"] == code


def test_background_retry_recovers_without_replaying_chat(api_headers, gemini, tmp_path):
    def success():
        return httpx.Response(200, json={"candidates": [
            {"content": {"parts": [{"text": json.dumps(PASS["parsed"])}]}}
        ]})
    gemini.side_effect = [httpx.ReadTimeout("timeout"), success(), success()]
    with TestClient(create_app(), headers=api_headers) as c:
        response = c.post("/runs?background=true", json=BODY)
        assert response.status_code == 202
        for _ in range(200):
            run = c.get(response.headers["location"]).json()
            if run["status"] in ("done", "error"):
                break
            time.sleep(0.01)
    assert run["status"] == "done" and not run["summary"]["errors"]
    assert len(run["turns"]) == len(run["verdicts"]) == 2
    assert gemini.call_count == 3
    assert gemini.call_args_list[0].args[0].content == gemini.call_args_list[1].args[0].content
    assert run["verdicts"][0]["judge_version"].startswith("llm-judge-v1+")
    assert (tmp_path / "usage.json").exists()


@pytest.mark.parametrize("valid", [True, False])
def test_gemini_report_offline(api_headers, gemini, valid):
    ref = "ORD-1001.customer_requested_ship_date" if valid else "ORD-1001.invalid_field"
    result = dict(PASS["parsed"], verdict="fail", category="R2",
                  citations=[{"type": "order_field", "ref": ref}])
    gemini.return_value = httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(result)}]}}],
        "modelVersion": "gemini-3.6-flash",
        "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 5},
    })
    with TestClient(create_app(), headers=api_headers) as client:
        response = client.post("/runs?background=true",
                               json={"scenario_ids": ["SC-001"], "defects": ["D1"]})
        assert response.status_code == 202
        path = response.headers["location"]
        for _ in range(300):
            run = client.get(path).json()
            if run["status"] in ("done", "error"):
                break
            time.sleep(0.01)
        assert run["status"] == "done" and not run["summary"]["errors"]
        report = client.get(path + "/report")
        assert report.status_code == 200
        report = report.json()
    assert gemini.call_count == 1
    request = gemini.call_args.args[0]
    assert request.url.host == "example.invalid"
    assert request.headers["x-goog-api-key"] == "offline-test"
    verdict, = run["verdicts"]
    assert verdict["citation_valid"] is valid
    assert verdict["verdict"] == ("fail" if valid else "needs_review")
    assert report["judge_models"] == ["gemini-3.6-flash"]
    assert report["judge_version"] == verdict["judge_version"]
    assert "usage" not in report
    assert report["turns"] == 1 and report["failed"] == int(valid)
    assert report["needs_review"] == int(not valid)
    usage = run["summary"]["usage"]
    assert usage["call_count"] == usage["http_attempts"] == 1
    assert (usage["input_tokens"], usage["output_tokens"]) == (20, 5)
    assert usage["calls"][0]["turn_id"] == verdict["turn_id"]


def test_r7_response_rule_review_survives_restart_without_blind_leak(api_headers, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'review.db'}")
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "llm")
    citation = {"type": "response_rule", "ref": "C1.禁止"}
    llm = Mock()
    llm.complete.return_value = {"parsed": {
        "category": "R7", "verdict": "fail", "confidence": 0.95,
        "reason": "offline-review-only", "citations": [citation],
    }}
    monkeypatch.setattr("app.api.main.make_llm", lambda: llm)
    with TestClient(create_app(), headers=api_headers) as c:
        run = c.post("/runs", json={"scenario_ids": ["SC-001"]}).json()
        url = "/runs/" + run["run_id"]
        turn_id = run["turns"][0]["turn_id"]
        verdict = run["verdicts"][0]
        assert verdict["verdict"] == "needs_review" and verdict["citation_valid"]
        assert verdict["category"] == "R7" and verdict["citations"][0]["ref"] == citation["ref"]
        annotation = {"turn_id": turn_id, "annotator": "reviewer", "category": "R4"}
        assert c.post("/annotations", json=annotation).json() == {"ok": True}

    with TestClient(create_app(), headers=api_headers) as c:
        report = c.get(url + "/report").json()
        assert report["review_turn_ids"] == [turn_id]
        assert report["citation_counts"]["response_rule"] == 1
        assert report["cases"][0]["verdict"] == verdict
        assert report["cases"][0]["annotation_count"] == 1
        assert c.get(url + "/annotations").json()["items"][0]["category"] == "R4"
        blind = c.get(url + "/blind")
        assert blind.status_code == 200 and blind.json()["total"] == 1
        for hidden in ("response_rule", citation["ref"], "offline-review-only", "defect_targets",
                       "reviewer", "needs_review", "R7", "R4"):
            assert hidden not in blind.text
