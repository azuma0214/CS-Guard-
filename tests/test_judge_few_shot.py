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
