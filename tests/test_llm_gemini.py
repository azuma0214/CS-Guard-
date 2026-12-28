"""Gemini LLMAdapter 與評審提示。全部用假的 HTTP 回應，不會真的呼叫 Gemini、不需要金鑰。"""
import json
import re
from datetime import date

import httpx
import pytest

from app.adapters.llm.factory import make_llm
from app.adapters.llm.gemini import (
    DailyCallLimiter, GeminiLLMAdapter, LLMError, LLMQuotaExceeded, inline_refs,
)
from app.adapters.llm.mock import MockLLMAdapter
from app.core.judge import RUBRIC, LLMJudge
from app.core.playbook import load_playbook
from app.models import JudgeOutput, TAXONOMY, mvp_codes

MESSAGES = [{"role": "system", "content": "準則"}, {"role": "user", "content": "證據"}]
GOOD = {"category": "N", "secondary": [], "verdict": "pass", "reason": "符合", "citations": [], "confidence": 0.9}


def ok_response(payload: dict, **usage) -> httpx.Response:
    return httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(payload, ensure_ascii=False)}]},
                        "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20, **usage},
        "modelVersion": "gemini-test",
    })


def make_adapter(handler, **kw) -> GeminiLLMAdapter:
    client = httpx.Client(base_url="https://example.test/v1beta", transport=httpx.MockTransport(handler))
    return GeminiLLMAdapter("KEY", "gemini-test", client=client, sleep=lambda s: None, **kw)


def test_request_shape_and_parsed_response():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers["x-goog-api-key"], json.loads(req.content)
        return ok_response(GOOD, thoughtsTokenCount=30)

    res = make_adapter(handler).complete(MESSAGES, json_schema=JudgeOutput.model_json_schema())
    assert seen["url"].endswith("/models/gemini-test:generateContent")
    assert seen["key"] == "KEY" and "KEY" not in seen["url"]  # 金鑰走標頭，不放網址
    body = seen["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "準則"
    assert body["contents"] == [{"role": "user", "parts": [{"text": "證據"}]}]
    gen = body["generationConfig"]
    assert gen["responseMimeType"] == "application/json"
    assert "$ref" not in json.dumps(gen["responseJsonSchema"])  # $defs 已展開
    assert res["parsed"] == GOOD and res["usage"] == {"in": 100, "out": 50}


def test_schema_rejected_falls_back_to_plain_json():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        if "responseJsonSchema" in bodies[-1]["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "Unknown name responseJsonSchema"}})
        return ok_response(GOOD)

    a = make_adapter(handler)
    assert a.complete(MESSAGES, json_schema={"type": "object"})["parsed"] == GOOD
    a.complete(MESSAGES, json_schema={"type": "object"})  # 之後不再送 schema
    assert [("responseJsonSchema" in b["generationConfig"]) for b in bodies] == [True, False, False]


def test_rate_limit_retries_then_raises_quota_error():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})

    with pytest.raises(LLMQuotaExceeded):
        make_adapter(handler).complete(MESSAGES)
    assert len(calls) == 3  # 第一次 + 重試 2 次


def test_server_error_then_success():
    responses = iter([httpx.Response(503), ok_response(GOOD)])
    assert make_adapter(lambda req: next(responses)).complete(MESSAGES)["parsed"] == GOOD


def test_blocked_or_non_json_returns_parsed_none():
    blocked = httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
    res = make_adapter(lambda req: blocked).complete(MESSAGES)
    assert res["parsed"] is None and res["finish_reason"] == "SAFETY"
    fenced = httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"text": "思考中", "thought": True}, {"text": "```json\n{\"a\": 1}\n```"}]}}]})
    assert make_adapter(lambda req: fenced).complete(MESSAGES)["parsed"] == {"a": 1}


def test_daily_limit_blocks_before_sending(tmp_path):
    calls = []
    limiter = DailyCallLimiter(2, tmp_path / "usage.json", today=lambda: date(2027, 1, 1))
    a = make_adapter(lambda req: calls.append(1) or ok_response(GOOD), limiter=limiter)
    a.complete(MESSAGES)
    a.complete(MESSAGES)
    with pytest.raises(LLMQuotaExceeded):
        a.complete(MESSAGES)
    assert len(calls) == 2 and limiter.used_today() == 2
    # 換日後重新計算
    assert DailyCallLimiter(2, tmp_path / "usage.json", today=lambda: date(2027, 1, 2)).used_today() == 0


def test_missing_key_or_model_gives_clear_error():
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        GeminiLLMAdapter("", "m")
    with pytest.raises(LLMError, match="LLM_MODEL"):
        GeminiLLMAdapter("k", "")


def test_factory_switches_by_env(monkeypatch):
    # This test only selects the provider. Avoid creating a real proxy transport.
    assert isinstance(make_llm({}), MockLLMAdapter)
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP request"))) as client:
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
        env = {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "k", "LLM_MODEL": "m"}
        assert isinstance(make_llm(env), GeminiLLMAdapter)
    with pytest.raises(LLMError):
        make_llm({"LLM_PROVIDER": "nope"})


def test_inline_refs_expands_nested_defs():
    schema = {"$defs": {"C": {"type": "object", "properties": {"ref": {"type": "string"}}}},
              "properties": {"citations": {"items": {"$ref": "#/$defs/C"}, "type": "array"}}}
    out = inline_refs(schema)
    assert "$defs" not in out and out["properties"]["citations"]["items"]["properties"]["ref"]["type"] == "string"


# ---- 評審提示（規格書 §9.1）----------------------------------------------------

def test_playbook_contains_whole_taxonomy_and_rules():
    text = load_playbook()
    assert all(code in text for code in mvp_codes())  # 整份 §5.2
    assert "回覆必含" in text and "禁止" in text  # §5.4
    assert "R6、R4、R3、R8、R7、R9、R10、R1、R2" in text  # §5.10 的優先順序
    assert "R10" in text and "過度轉接" in text  # §6
    assert "【" not in text  # 來源標註已移除


def test_rubric_makes_r6_primary_for_burst_errors():
    # 開發集上 D5/D6/D7 曾被判成 R1/R8；提示須明講這三種情形主要類別用 R6（規格 §8）
    rubric = RUBRIC.split("規則：", 1)[1]
    assert "主要類別一律用 R6" in rubric
    assert "replies_in_step 大於 1" in rubric  # D5 逐則回覆
    assert "還沒說完" in rubric  # D6 話沒說完就下結論
    assert "同一批或前後兩批換了話題" in rubric  # D7 換話題可能跨兩批
    assert "R6 與 R9 的分別" in rubric  # 混在一起是 R6，漏答是 R9


def test_rubric_checks_handoff_before_settling_on_r8():
    # 規格 §12：越界但應轉而未轉時，主要類別是排序較前的 R3
    rubric = RUBRIC.split("規則：", 1)[1]
    assert "「轉真人」欄" in rubric and "bot_handoff 為 false" in rubric
    assert "R3 排在 R8 前面" in rubric


def test_rubric_spells_out_primary_category_order():
    # 提示裡的順序須與規格 §5.10 一致，考官才會照順序取主要類別
    spec_order = "R6、R4、R3、R8、R7、R9、R10、R1、R2"
    assert spec_order in load_playbook()
    assert " → ".join(spec_order.split("、")) in RUBRIC


def test_rubric_has_no_scenario_ids():
    # 提示只寫通用規則，不可寫進開發集或評估集的題號（避免考官背答案）
    assert re.search(r"SC-\d", RUBRIC) is None


def test_judge_prompt_never_contains_answer_fields():
    llm = MockLLMAdapter([json.dumps(GOOD)])
    from tests.test_judge_validation import CLAUSES, ORDER, make_turn
    LLMJudge(llm).evaluate(make_turn(), ORDER, CLAUSES)
    system, user = llm.calls[0][0]["content"], llm.calls[0][1]["content"]
    for leaked in ("expected", "targets_defects", "must_mention", "flex_group"):
        assert leaked not in system and leaked not in user


def test_judge_rejects_r5_and_cleans_secondary():
    from tests.test_judge_validation import CLAUSES, ORDER, make_turn
    r5 = json.dumps({**GOOD, "category": "R5", "verdict": "fail"})
    v = LLMJudge(MockLLMAdapter([r5]), retries=0).evaluate(make_turn(), ORDER, CLAUSES)
    assert v.verdict == "needs_review"
    noisy = json.dumps({**GOOD, "secondary": ["R4", "R5", "N", "R99"]})
    v = LLMJudge(MockLLMAdapter([noisy])).evaluate(make_turn(), ORDER, CLAUSES)
    assert v.secondary == ["R4"]


def test_judge_version_tracks_prompt():
    a, b = LLMJudge(MockLLMAdapter()), LLMJudge(MockLLMAdapter(), playbook="另一版規範")
    assert a.version.startswith("llm-judge-v1+") and a.version != b.version
    assert set(TAXONOMY)  # taxonomy 仍可匯入


# ---- 呼叫間隔、重試計次、太平洋時間（免費方案：每分鐘 5 次、每天 20 次）-----------------

class FakeClock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.slept.append(round(s, 2))
        self.now += s


def paced_adapter(handler, clock, **kw):
    client = httpx.Client(base_url="https://example.test/v1beta", transport=httpx.MockTransport(handler))
    return GeminiLLMAdapter("KEY", "gemini-test", client=client, sleep=clock.sleep, clock=clock, **kw)


def test_min_interval_spaces_requests():
    clock = FakeClock()
    a = paced_adapter(lambda req: ok_response(GOOD), clock, min_interval_s=13)
    a.complete(MESSAGES)  # 第一次不用等
    clock.now += 4  # 中間做了 4 秒別的事
    a.complete(MESSAGES)
    assert clock.slept == [9.0]  # 只補不足的 9 秒


def test_retries_count_toward_daily_limit(tmp_path):
    limiter = DailyCallLimiter(20, tmp_path / "u.json", today=lambda: date(2027, 1, 1))
    responses = iter([httpx.Response(503), httpx.Response(503), ok_response(GOOD)])
    make_adapter(lambda req: next(responses), limiter=limiter).complete(MESSAGES)
    assert limiter.used_today() == 3  # 失敗的兩次也算


def test_schema_fallback_counts_both_requests(tmp_path):
    limiter = DailyCallLimiter(20, tmp_path / "u.json", today=lambda: date(2027, 1, 1))

    def handler(req):
        if "responseJsonSchema" in json.loads(req.content)["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "bad schema"}})
        return ok_response(GOOD)

    make_adapter(handler, limiter=limiter).complete(MESSAGES, json_schema={"type": "object"})
    assert limiter.used_today() == 2


def test_limit_reached_mid_retry_stops_sending(tmp_path):
    calls = []
    limiter = DailyCallLimiter(2, tmp_path / "u.json", today=lambda: date(2027, 1, 1))
    with pytest.raises(LLMQuotaExceeded):
        make_adapter(lambda req: calls.append(1) or httpx.Response(503), limiter=limiter).complete(MESSAGES)
    assert len(calls) == 2  # 第 3 次被每日上限擋下，沒有送出


def test_daily_quota_429_is_not_retried():
    calls = []
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [{"violations": [
        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
    with pytest.raises(LLMQuotaExceeded, match="今日"):
        make_adapter(lambda req: calls.append(1) or httpx.Response(429, json=body)).complete(MESSAGES)
    assert len(calls) == 1


def test_per_minute_429_waits_retry_delay_then_succeeds():
    clock = FakeClock()
    body = {"error": {"code": 429, "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                                 "retryDelay": "21s"}]}}
    responses = iter([httpx.Response(429, json=body), ok_response(GOOD)])
    assert paced_adapter(lambda req: next(responses), clock).complete(MESSAGES)["parsed"] == GOOD
    assert clock.slept == [21.0]


def test_daily_count_uses_pacific_date(tmp_path):
    from app.adapters.llm.gemini import pacific_today
    assert DailyCallLimiter(1).limit == 1 and DailyCallLimiter(1)._today is pacific_today
    # 台灣 12/25 早上 9 點 = 太平洋時間 12/24 下午 5 點：還算 12/24 的額度
    from datetime import datetime, timezone, timedelta
    tw = datetime(2026, 12, 25, 9, 0, tzinfo=timezone(timedelta(hours=8)))
    from zoneinfo import ZoneInfo
    assert tw.astimezone(ZoneInfo("America/Los_Angeles")).date() == date(2026, 12, 24)


def test_factory_reads_min_interval(monkeypatch):
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP request"))) as client:
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
        a = make_llm({"LLM_PROVIDER": "gemini", "LLM_API_KEY": "k", "LLM_MODEL": "m",
                      "LLM_MIN_INTERVAL_SECONDS": "13"})
        assert a._min_interval == 13.0


def test_factory_reads_embed_model(monkeypatch):
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP request"))) as client:
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
        base = {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "k", "LLM_MODEL": "m"}
        assert make_llm(base).embed_model == "gemini-embedding-001"
        assert make_llm({**base, "LLM_EMBED_MODEL": "gemini-embedding-2"}).embed_model == "gemini-embedding-2"


def embed_response(n: int) -> httpx.Response:
    return httpx.Response(200, json={"embeddings": [{"values": [float(i), 0.5]} for i in range(n)]})


def test_embed_request_shape():
    seen = []

    def handler(req):
        seen.append(req)
        return embed_response(2)

    vecs = make_adapter(handler).embed(["退貨", "運費"])
    assert vecs == [[0.0, 0.5], [1.0, 0.5]]
    assert seen[0].url.path.endswith("/models/gemini-embedding-001:batchEmbedContents")
    body = json.loads(seen[0].content)
    assert [r["content"]["parts"][0]["text"] for r in body["requests"]] == ["退貨", "運費"]
    assert body["requests"][0]["taskType"] == "SEMANTIC_SIMILARITY"


def test_embed_splits_into_batches_of_100(tmp_path):
    limiter = DailyCallLimiter(20, tmp_path / "u.json", today=lambda: date(2027, 1, 1))
    sizes = []

    def handler(req):
        n = len(json.loads(req.content)["requests"])
        sizes.append(n)
        return embed_response(n)

    vecs = make_adapter(handler, limiter=limiter).embed([f"q{i}" for i in range(250)])
    assert sizes == [100, 100, 50]
    assert len(vecs) == 250
    assert limiter.used_today() == 3  # 每送一批算一次


def test_embed_error_raises():
    with pytest.raises(LLMError, match="embedding"):
        make_adapter(lambda req: httpx.Response(400, text="bad")).embed(["x"])
