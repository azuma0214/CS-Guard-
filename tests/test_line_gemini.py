"""End-to-end LINE grading with an offline Gemini HTTP transport."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.llm.factory import make_llm
from app.adapters.llm.gemini import DailyCallLimiter, LLMQuotaExceeded
from app.api import line_shopbot
from app.core.line_gemini import LineGeminiJudge, PROMPT
from app.core.line_review import Exchange, LineReview
from app.core.playbook import playbook_version
from test_line_review import INVITE, RECEIVED, wait_row
from test_line_shopbot import post

FAIL = dict(
    category="R7",
    verdict="fail",
    confidence=0.99,
    reason="門檻錯誤",
    citations=[dict(type="policy_clause", ref="FREE-1.1")],
)


def response(payload=FAIL):
    return httpx.Response(
        200,
        json={
            "modelVersion": "gemini-3.6-flash-test",
            "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}],
        },
    )


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    env = dict(
        LLM_PROVIDER="gemini",
        LLM_API_KEY="offline-test",
        LLM_MODEL="gemini-3.6-flash",
        LLM_DAILY_CALL_LIMIT="5",
        LLM_MIN_INTERVAL_SECONDS="0",
        LLM_USAGE_FILE=str(tmp_path / "usage.json"),
        CSGUARD_JUDGE_FEWSHOT="1",
        CSGUARD_JUDGE_CACHE="1",
        CSGUARD_RETRIEVAL="keyword",
    )
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(line_shopbot, "load_dotenv", lambda: None)
    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda *_: pytest.fail("unexpected network"),
    )
    return env


def test_webhook_gemini_after_reply(tmp_path, monkeypatch, cfg):
    sent, bodies = [], []
    waiting, release, next_reply = Event(), Event(), Event()

    def deliver(req):
        obj = json.loads(req.content)
        sent.append(obj["messages"][0]["text"])
        if obj["replyToken"] == "token-4":
            next_reply.set()
        return httpx.Response(200)

    def gemini(_, req):
        bodies.append((len(sent), json.loads(req.content)))
        waiting.set()
        release.wait(5)
        return response()

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", gemini)
    review = LineReview(tmp_path / "line-review.sqlite")
    review.switch("D9")
    app = line_shopbot.build(
        "test-key",
        "test-token",
        INVITE,
        tmp_path / "line.sqlite",
        mode="shopbot",
        judge_mode="gemini",
        delay=0.01,
        transport=httpx.MockTransport(deliver),
    )
    stamp = int(datetime.fromisoformat(RECEIVED).timestamp() * 1000)
    with TestClient(app) as c:
        post(c, 1, "wrong")
        post(c, 2, INVITE)
        assert post(c, 3, "滿多少免運", timestamp=stamp) == 200
        try:
            assert waiting.wait(2)
            assert "800" in sent[1]
            assert post(c, 4, "滿多少免運", timestamp=stamp) == 200
            assert next_reply.wait(2)
        finally:
            release.set()
        row = wait_row(review, 2)
    assert len(bodies) == 2 and bodies[0][0] == 2
    system = bodies[0][1]["systemInstruction"]["parts"][0]["text"]
    assert (
        "llm-judge-v1+" + playbook_version(system) == PROMPT == "llm-judge-v1+7592acda"
    )
    evidence = json.loads(bodies[-1][1]["contents"][0]["parts"][0]["text"])
    assert evidence["history"][0]["bot_reply"] == sent[1]
    assert evidence["received_at"] == RECEIVED and len(evidence["policy_clauses"]) == 36
    assert not any(
        x in str(evidence)
        for x in (INVITE, "token-", "defects", "D9", "tester", row["conversation"])
    )
    assert row["model"] == "gemini-3.6-flash-test" and row["version"] == PROMPT
    assert (row["category"], row["citation"]) == ("R7", "FREE-1.1")


def test_masked_history_and_order(tmp_path, monkeypatch, cfg):
    observed = []

    def gemini(_, req):
        observed.append(
            json.loads(json.loads(req.content)["contents"][0]["parts"][0]["text"])
        )
        return response(
            dict(
                FAIL,
                secondary=["R2"],
                citations=[
                    dict(
                        type="order_field", ref="ORD-1023.customer_requested_ship_date"
                    )
                ],
            )
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", gemini)
    store = LineReview(tmp_path / "line.sqlite", judge=LineGeminiJudge(cfg))
    store.record(
        "demo",
        store.state(),
        Exchange("ORD-1023 a@b.com", "0912345678", RECEIVED, True),
    )
    store.record(
        "demo",
        store.state(),
        Exchange("最後以哪天為準？", "預計 3/10", RECEIVED, False),
    )
    assert observed[0]["bot_handoff"] and not observed[1]["bot_handoff"]
    assert observed[1]["history"][0]["bot_handoff"]
    assert observed[1]["order"]["order_id"] == "ORD-1023"
    assert "a@b.com" not in str(observed) and "0912345678" not in str(observed)
    assert store.report(False)["items"][0]["secondary"] == ["R2"]


def test_both_limits_and_retries(tmp_path, monkeypatch, cfg):
    cfg["LLM_DAILY_CALL_LIMIT"] = "3"
    requests = []

    def gemini(_, req):
        requests.append(req.url.path)
        return httpx.Response(400) if len(requests) == 2 else response()

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", gemini)
    formal = make_llm(cfg)
    formal.complete([{"role": "user", "content": "offline"}])
    path = tmp_path / "line.sqlite"
    store = LineReview(path, limit=2, judge=LineGeminiJudge(cfg))
    for _ in range(3):
        store.record(
            "test", store.state(), Exchange("滿多少免運", "800", RECEIVED, False)
        )
    data = store.report(False)
    local, shared, success = data["items"]
    assert data["used"] == 2 and len(requests) == 3
    assert success["category"] == "R7"
    assert local["verdict"] == shared["verdict"] == "needs_review"
    assert "LINE" in local["reason"] and "共用" in shared["reason"]
    with pytest.raises(LLMQuotaExceeded):
        formal.complete([{"role": "user", "content": "offline"}])
    assert len(requests) == 3


@pytest.mark.parametrize(
    "case",
    [
        "timeout",
        "quota",
        "invalid",
        "bad_ref",
        "version",
        "no_key",
        "no_limit",
        "line_zero",
        "broken_counter",
    ],
)
def test_failure_never_uses_rule_judge(case, tmp_path, monkeypatch, cfg):
    calls = []

    def gemini(_, req):
        calls.append(1)
        if case == "timeout":
            raise httpx.ReadTimeout("sensitive detail")
        if case == "quota":
            return httpx.Response(429, text="per day sensitive detail")
        if case == "bad_ref":
            return response(
                dict(FAIL, citations=[dict(type="policy_clause", ref="invalid")])
            )
        return response({"invalid": "sensitive detail"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", gemini)
    if case == "version":
        monkeypatch.setattr("app.core.judge.LLMJudge.base_version", "old")
    if case == "no_key":
        cfg["LLM_API_KEY"] = ""
    if case == "no_limit":
        cfg["LLM_DAILY_CALL_LIMIT"] = "0"
    if case == "broken_counter":
        (tmp_path / "usage.json").write_text("{")
    store = LineReview(
        tmp_path / "line.sqlite",
        limit=0 if case == "line_zero" else 5,
        judge=LineGeminiJudge(cfg),
    )
    store.record(
        "test", store.state(), Exchange("滿多少免運", "滿 NT$800 免運", RECEIVED, False)
    )
    row = store.report(True)["items"][0]
    assert row["verdict"] == "needs_review" and row["category"] is None
    assert "sensitive detail" not in str(row) and "offline-test" not in str(row)
    assert len(calls) == {"timeout": 3, "quota": 1, "invalid": 1, "bad_ref": 1}.get(
        case, 0
    )


def test_last_shared_slot_is_atomic(tmp_path):
    path = tmp_path / "shared.json"

    def reserve(_):
        try:
            DailyCallLimiter(1, path).take()
            return 1
        except LLMQuotaExceeded:
            return 0

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(reserve, range(16))) == 1
    assert DailyCallLimiter(1, path).used_today() == 1


def test_cli_check_without_calls(tmp_path, cfg, monkeypatch, capsys):
    from scripts import line_demo as demo

    monkeypatch.setattr(demo, "FOLDER", tmp_path)
    monkeypatch.setattr(demo, "ENV", tmp_path / ".env")
    monkeypatch.setattr(demo.shutil, "which", lambda _: "offline")
    monkeypatch.setattr(
        demo.sys, "argv", ["line_demo", "--check", "--shopbot", "--gemini"]
    )
    demo.init(demo.ENV)
    values = demo.settings(demo.ENV)
    demo.ENV.write_text("".join(f"{k}={v or 'test-only'}\n" for k, v in values.items()))
    demo.main()
    output = capsys.readouterr().out
    assert PROMPT in output and cfg["LLM_MODEL"] in output
    assert values["LINE_DEMO_INVITE"] not in output and "offline-test" not in output
    assert not (tmp_path / "usage.json").exists()


def test_success_and_silent_turn(tmp_path, cfg, monkeypatch):
    def gemini(_, req):
        turn = json.loads(json.loads(req.content)["contents"][0]["parts"][0]["text"])
        assert turn["replies_in_step"] == 0 and turn["bot_reply"] == ""
        return response(
            dict(category="N", verdict="pass", reason="結束語", confidence=0.95)
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", gemini)
    store = LineReview(tmp_path / "line.sqlite", judge=LineGeminiJudge(cfg))
    store.record("test", store.state(), Exchange("謝謝", "", RECEIVED, False))
    row = store.report(False)["items"][0]
    assert row["verdict"] == "pass" and row["category"] == "N"
