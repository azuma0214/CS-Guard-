"""§11.1：考官的相同輸入快取。預設關閉；開啟時相同輸入不再呼叫模型，提示或輸入一變就重新呼叫。"""
import json

from app.adapters.llm.mock import MockLLMAdapter
from app.adapters.llm.usage import Usage
from app.core.judge import LLMJudge
from app.core.judge_cache import JudgeCache, cache_enabled, make_judge_cache
from app.models import Message, Turn

CLAUSES = [{"clause_id": "SHIP-3.2", "title": "指定出貨日", "text": "須確認指定日期。"}]
OK = json.dumps({"category": "R2", "verdict": "fail", "reason": "漏了指定日", "confidence": 0.9,
                 "citations": [{"type": "policy_clause", "ref": "SHIP-3.2"}]})


def turn(turn_id="T-1", reply="預計 1/12 出貨。"):
    return Turn(turn_id=turn_id, run_id="R", scenario_id="SC-001", step_index=0, reply_index=0,
                customer_burst=[Message(text="我想確認出貨時間")], bot_reply=reply, bot_handoff=False,
                replies_in_step=1)


def test_cache_is_off_by_default(monkeypatch):
    monkeypatch.delenv("CSGUARD_JUDGE_CACHE", raising=False)
    assert not cache_enabled() and make_judge_cache() is None
    llm = MockLLMAdapter([OK])
    judge = LLMJudge(llm, retries=0)
    judge.evaluate(turn(), None, CLAUSES)
    judge.evaluate(turn(), None, CLAUSES)
    assert len(llm.calls) == 2  # 沒開快取：每次都真的呼叫


def test_env_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("CSGUARD_JUDGE_CACHE", "1")
    monkeypatch.setenv("CSGUARD_JUDGE_CACHE_DIR", str(tmp_path))
    cache = make_judge_cache()
    assert isinstance(cache, JudgeCache) and cache.dir == tmp_path


def test_same_input_hits_cache_and_keeps_turn_id(tmp_path):
    llm = MockLLMAdapter([OK])
    judge = LLMJudge(llm, retries=0, cache=JudgeCache(tmp_path))
    first = judge.evaluate(turn("T-1"), None, CLAUSES)
    second = judge.evaluate(turn("T-2"), None, CLAUSES)  # 不同批次、內容相同
    assert len(llm.calls) == 1
    assert second.turn_id == "T-2"
    assert (second.verdict, second.category, second.citations) == (first.verdict, first.category, first.citations)


def test_changed_input_or_prompt_calls_again(tmp_path):
    llm = MockLLMAdapter([OK])
    cache = JudgeCache(tmp_path)
    LLMJudge(llm, retries=0, cache=cache).evaluate(turn(), None, CLAUSES)
    LLMJudge(llm, retries=0, cache=cache).evaluate(turn(reply="預計 1/20 出貨。"), None, CLAUSES)
    LLMJudge(llm, retries=0, cache=cache, playbook="另一份規範").evaluate(turn(), None, CLAUSES)
    other = MockLLMAdapter([OK], model="another-model")
    LLMJudge(other, retries=0, cache=cache).evaluate(turn(), None, CLAUSES)
    assert len(llm.calls) == 3 and len(other.calls) == 1


def test_invalid_output_is_not_cached(tmp_path):
    llm = MockLLMAdapter(["不是 JSON", OK])
    judge = LLMJudge(llm, retries=0, cache=JudgeCache(tmp_path))
    assert judge.evaluate(turn(), None, CLAUSES).verdict == "needs_review"
    assert judge.evaluate(turn(), None, CLAUSES).verdict == "fail"  # 壞掉的輸出沒存，所以重新呼叫
    assert len(llm.calls) == 2


def test_cache_hit_is_recorded_without_tokens(tmp_path):
    llm = MockLLMAdapter([OK])
    judge = LLMJudge(llm, retries=0, cache=JudgeCache(tmp_path))
    usage = Usage()
    for tid in ("T-1", "T-2"):
        with usage.observe(tid):
            judge.evaluate(turn(tid), None, CLAUSES)
    first, second = usage.summary()["calls"]
    assert first["status"] == "returned"
    assert second["status"] == "cached" and second["model"] == "mock-llm"
    assert (second["http_attempts"], second["input_tokens"], second["estimated_usd"]) == (0, 0, 0.0)


def test_cache_file_holds_no_prompt_or_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "secret-key-should-not-appear")
    LLMJudge(MockLLMAdapter([OK]), retries=0, cache=JudgeCache(tmp_path)).evaluate(turn(), None, CLAUSES)
    (path,) = tmp_path.rglob("*.json")
    text = path.read_text(encoding="utf-8")
    assert set(json.loads(text)) <= {"parsed", "model", "usage", "usage_available"}
    assert "secret-key" not in text and "我想確認出貨時間" not in text


def test_corrupt_cache_file_is_ignored(tmp_path):
    llm = MockLLMAdapter([OK])
    cache = JudgeCache(tmp_path)
    judge = LLMJudge(llm, retries=0, cache=cache)
    judge.evaluate(turn(), None, CLAUSES)
    (path,) = tmp_path.rglob("*.json")
    path.write_text("{壞掉", encoding="utf-8")
    assert judge.evaluate(turn(), None, CLAUSES).verdict == "fail"
    assert len(llm.calls) == 2
