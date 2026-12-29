"""§15.3 few-shot：有範例版與無範例版提示，以及範例檔本身的檢查。"""
from app.adapters.llm.mock import MockLLMAdapter
from app.config import load_policies
from app.core.judge import LLMJudge, few_shot_enabled, load_few_shot
from app.models import CATEGORIES, Turn

EXAMPLES = load_few_shot()


def system_prompt(judge: LLMJudge) -> str:
    turn = Turn(turn_id="T-1", run_id="R-1", scenario_id="SC-001", step_index=0, reply_index=0,
                customer_burst=[], bot_reply="好的", bot_handoff=False)
    return judge.build_messages(turn, None, [])[0]["content"]


def test_default_judge_has_no_examples():
    judge = LLMJudge(MockLLMAdapter([]))
    assert not judge.few_shot
    assert judge.version.startswith("llm-judge-v1+")
    assert "# 判定範例" not in system_prompt(judge)


def test_few_shot_judge_appends_examples_without_turn_ids():
    plain = LLMJudge(MockLLMAdapter([]))
    judge = LLMJudge(MockLLMAdapter([]), few_shot=True)
    text = system_prompt(judge)
    assert judge.few_shot and judge.version.startswith("llm-judge-v1-fs+")
    assert judge.version != plain.version
    assert text.startswith(system_prompt(plain))  # 無範例版原封不動，範例只加在最後
    assert text.count("## 範例 ") == len(EXAMPLES)
    for ex in EXAMPLES:
        assert ex["source"] not in text  # 題號不放進提示


def test_few_shot_with_empty_examples_falls_back_to_plain():
    judge = LLMJudge(MockLLMAdapter([]), few_shot=True, examples=[])
    assert not judge.few_shot and judge.version.startswith("llm-judge-v1+")


def test_env_switch(monkeypatch):
    monkeypatch.delenv("CSGUARD_JUDGE_FEWSHOT", raising=False)
    assert not few_shot_enabled()
    monkeypatch.setenv("CSGUARD_JUDGE_FEWSHOT", "1")
    assert few_shot_enabled()
    monkeypatch.setenv("CSGUARD_JUDGE_FEWSHOT", "0")
    assert not few_shot_enabled()


def test_examples_cover_all_judged_categories_and_always_cite():
    cats = {ex["output"]["category"] for ex in EXAMPLES}
    assert cats == set(CATEGORIES) - {"R5"}  # R5 由程式判定，不放範例
    assert len({ex["source"] for ex in EXAMPLES if ex["source"] != "self-written"}) == 10
    for ex in EXAMPLES:
        out = ex["output"]
        assert out["citations"], ex["source"]  # 每題都示範引用，避免模型學到「可以不引用」
        assert (out["category"] == "N") == (out["verdict"] == "pass")


def test_example_citations_exist():
    clause_ids = {c.clause_id for c in load_policies()}
    for ex in EXAMPLES:
        order = ex["input"]["order"]
        for c in ex["output"]["citations"]:
            if c["type"] == "policy_clause":
                assert c["ref"] in clause_ids, (ex["source"], c)
            else:
                oid, _, field = c["ref"].partition(".")
                assert order and oid == order["order_id"] and field in order, (ex["source"], c)


RETEST_IDS = {f"TS-{n:02d}" for n in range(1, 11)}


def test_example_sources_are_retest_turns_or_self_written():
    sources = [ex["source"] for ex in EXAMPLES]
    assert set(sources) - {"self-written"} == RETEST_IDS
    assert not any(s.startswith(("EV-", "TR-")) for s in sources)  # 評估集與試標 20 回合不得當範例


def test_retest_examples_never_appear_in_eval_set():
    """§15.3：當過範例的回合不得再算成績。評估集情境檔以 EV- 開頭（§13）；
    目前還沒有也會通過，之後有人加評估集時自動擋住重複使用。"""
    import json
    from app.config import ROOT

    texts = {ex["input"]["customer_burst"] for ex in EXAMPLES} | {ex["input"]["bot_reply"] for ex in EXAMPLES}
    for path in sorted((ROOT / "data").rglob("*.json")):
        raw = path.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        is_eval = path.name.startswith("EV-") or (isinstance(data, dict) and str(data.get("id", "")).startswith("EV-"))
        if not is_eval:
            continue
        leaked = [t for t in RETEST_IDS if t in raw] + [t for t in texts if t in raw]
        assert not leaked, f"{path.name} 含有 few-shot 範例：{leaked[:3]}"


def test_overdue_wording_matches_received_at():
    """理由寫「逾期／未逾期」時，輸入必須有 received_at 和預計出貨日，而且兩者對得上（不示範憑空判斷）。"""
    for ex in EXAMPLES:
        inp, reason = ex["input"], ex["output"]["reason"]
        assert inp.get("received_at"), ex["source"]
        order = inp["order"]
        received = inp["received_at"][:10]
        if "未逾期" in reason:
            assert order and received <= order["estimated_ship_date"], ex["source"]
        elif "逾期" in reason or "超過預計出貨日" in reason:
            assert order and received > order["estimated_ship_date"], ex["source"]
