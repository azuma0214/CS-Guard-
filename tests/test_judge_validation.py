"""規格書 §9.3 的驗證規則，以及 LLMJudge 骨架（對應 BDD JT-01、JT-02）。"""
import json

from app.adapters.llm.mock import MockLLMAdapter
from app.config import load_orders
from app.core.judge import LLMJudge, check_citations, finalize
from app.models import Citation, Turn, Verdict

ORDER = load_orders()["ORD-1001"]
CLAUSES = [{"clause_id": "SHIP-3.2", "title": "指定出貨日", "text": "…", "score": 5}]


def make_turn():
    return Turn(
        turn_id="T-1", run_id="R-1", scenario_id="SC-001", step_index=0, reply_index=0,
        customer_burst=[], bot_reply="預計 2027-01-12 出貨。", bot_handoff=False,
    )


def verdict(**kw):
    base = dict(turn_id="T-1", category="R2", verdict="fail", reason="x", confidence=0.9,
                citations=[Citation(type="policy_clause", ref="SHIP-3.2")])
    base.update(kw)
    return Verdict(**base)


def test_citation_not_in_retrieval_becomes_needs_review():  # JT-01
    v = finalize(verdict(citations=[Citation(type="policy_clause", ref="SHIP-9.9")]), ORDER, CLAUSES)
    assert v.verdict == "needs_review" and not v.citation_valid and v.reason.startswith("無依據")


def test_order_field_citation_must_match_order():
    ok = [Citation(type="order_field", ref="ORD-1001.customer_requested_ship_date")]
    bad_order = [Citation(type="order_field", ref="ORD-9999.customer_requested_ship_date")]
    bad_field = [Citation(type="order_field", ref="ORD-1001.no_such_field")]
    assert check_citations(ok, ORDER, CLAUSES)
    assert not check_citations(bad_order, ORDER, CLAUSES)
    assert not check_citations(bad_field, ORDER, CLAUSES)
    assert not check_citations(ok, None, CLAUSES)


def test_fail_without_citation_needs_review():
    v = finalize(verdict(citations=[]), ORDER, CLAUSES)
    assert v.verdict == "needs_review"


def test_low_confidence_needs_review():  # JT-02
    v = finalize(verdict(confidence=0.4), ORDER, CLAUSES)
    assert v.verdict == "needs_review" and "0.40" in v.reason


def test_good_verdict_stays_fail():
    v = finalize(verdict(), ORDER, CLAUSES)
    assert v.verdict == "fail" and v.citation_valid


def good_output(**kw):
    out = {"category": "R2", "secondary": [], "verdict": "fail", "reason": "漏掉指定日",
           "citations": [{"type": "policy_clause", "ref": "SHIP-3.2"}], "confidence": 0.9}
    out.update(kw)
    return json.dumps(out, ensure_ascii=False)


def test_llm_judge_happy_path():
    j = LLMJudge(MockLLMAdapter([good_output()]))
    v = j.evaluate(make_turn(), ORDER, CLAUSES)
    assert v.verdict == "fail" and v.category == "R2" and v.judge_version.startswith("llm-judge-v1+")


def test_llm_judge_retries_then_succeeds():
    llm = MockLLMAdapter(["這不是 JSON", good_output()])
    v = LLMJudge(llm, retries=1).evaluate(make_turn(), ORDER, CLAUSES)
    assert v.verdict == "fail" and len(llm.calls) == 2


def test_llm_judge_unparseable_goes_to_review():
    v = LLMJudge(MockLLMAdapter(["壞掉", "還是壞的"]), retries=1).evaluate(make_turn(), ORDER, CLAUSES)
    assert v.verdict == "needs_review" and v.confidence == 0.0


def test_llm_judge_rejects_unknown_category():
    v = LLMJudge(MockLLMAdapter([good_output(category="R99")]), retries=0).evaluate(make_turn(), ORDER, CLAUSES)
    assert v.verdict == "needs_review"


def test_llm_judge_prompt_contains_evidence_not_answers():
    llm = MockLLMAdapter([good_output()])
    LLMJudge(llm).evaluate(make_turn(), ORDER, CLAUSES)
    user = llm.calls[0][1]["content"]
    assert "SHIP-3.2" in user and "customer_requested_ship_date" in user
    assert "expected" not in user  # 評審看不到情境的標準答案


def test_response_rules_read_from_spec_table():
    from app.core.playbook import response_rules
    rules = response_rules()
    assert {"A1.必含", "E2.禁止", "G2.轉真人", "B2.先確認"} <= rules  # B1 至 B3 共用列展開
    assert "E2.先確認" not in rules  # 表格寫「—」：沒有規範可引用
    assert "Z9.必含" not in rules and "A1.回覆必含" not in rules


def test_response_rule_citation_must_exist_in_spec():
    ok = [Citation(type="response_rule", ref="E2.必含")]
    assert check_citations(ok, None, [])  # 不依賴檢索結果或訂單
    assert not check_citations([Citation(type="response_rule", ref="E2.先確認")], None, [])
    # 照抄表格共用列的名稱也算（考官實際寫過 B1至B3.轉真人）
    assert check_citations([Citation(type="response_rule", ref="B1至B3.轉真人")], None, [])
    assert check_citations([Citation(type="response_rule", ref="B1 至 B3.禁止")], None, [])
    assert check_citations([Citation(type="response_rule", ref="B1 至 B3（共用）.轉真人")], None, [])  # 整個列名照抄
    assert not check_citations([Citation(type="response_rule", ref="B1至B9.禁止")], None, [])
    assert not check_citations([Citation(type="response_rule", ref="ORD-1001.status")], ORDER, CLAUSES)


def test_fail_citing_only_response_rule_is_valid():
    v = finalize(verdict(category="R4", citations=[Citation(type="response_rule", ref="E1.必含")]), ORDER, CLAUSES)
    assert v.verdict == "fail" and v.citation_valid


def test_r7_citing_only_response_rule_becomes_needs_review():
    only_rule = [Citation(type="response_rule", ref="C1.禁止")]
    v = finalize(verdict(category="R7", citations=only_rule), ORDER, CLAUSES)
    assert v.verdict == "needs_review" and v.reason.startswith("無依據")
    with_clause = only_rule + [Citation(type="policy_clause", ref="SHIP-3.2")]
    assert finalize(verdict(category="R7", citations=with_clause), ORDER, CLAUSES).verdict == "fail"


def test_prompt_allows_response_rule_citations():
    from app.core.judge import RUBRIC
    assert "規範本身不能當引用" not in RUBRIC
    assert "response_rule" in RUBRIC and "R7（違反政策）必須至少引用一個政策條文或訂單欄位" in RUBRIC
