import csv

from eval.tune_faq_thresholds import (
    check_with_rule, evaluate, report, score_questions, tune, wilson, write_curves,
)

ENTRIES = [
    {"faq_id": "FAQ-A1-01", "label": "A1", "questions": ["何時出貨"]},
    {"faq_id": "FAQ-C1-01", "label": "C1", "questions": ["我要取消訂單"]},
]
QUESTIONS = [
    {"text": "什麼時候會寄", "subcategory": "A1"},
    {"text": "請問多久出貨", "subcategory": "A1"},
    {"text": "可以取消嗎", "subcategory": "C1"},
    {"text": "你們有賣手機嗎", "subcategory": None},
]
VECTORS = {
    "何時出貨": [1, 0], "我要取消訂單": [0, 1],
    "什麼時候會寄": [1, 0.3], "請問多久出貨": [1, 0.6],
    "可以取消嗎": [0.2, 1], "你們有賣手機嗎": [1, 1],
}


def test_score_questions_groups_by_true_category():
    groups = score_questions(ENTRIES, QUESTIONS, VECTORS)
    assert [r["text"] for r in groups["low"]] == ["什麼時候會寄", "請問多久出貨", "你們有賣手機嗎"]
    assert [r["text"] for r in groups["high"]] == ["可以取消嗎"]
    off = groups["low"][2]
    assert (off["in_scope"], off["correct"]) == (False, False)
    assert all(r["correct"] for r in groups["low"][:2])
    assert [r["matched_group"] for r in groups["low"]] == ["low", "low", "low"]


def test_high_risk_question_matched_to_low_entry_stays_in_high_group():
    vectors = {**VECTORS, "可以取消嗎": [1, 0.1]}  # 很像出貨問法，會配到 A1（低風險）
    groups = score_questions(ENTRIES, [{"text": "可以取消嗎", "subcategory": "C1"}], vectors)
    assert groups["low"] == []
    r = groups["high"][0]
    assert (r["matched_group"], r["correct"]) == ("low", False)


def test_tune_gives_both_groups_and_lo_below_hi():
    chosen = tune(score_questions(ENTRIES, QUESTIONS, VECTORS), max_wrong_high=0)
    for g in ("low", "high"):
        assert chosen[g]["lo"] < chosen[g]["hi"]  # §5.6：一定要留追問這一段


def test_tune_empty_group_is_none():
    assert tune({"low": [], "high": []}) == {"low": None, "high": None}


def rec(score, in_scope, correct, matched_group):
    return {"score": score, "in_scope": in_scope, "correct": correct, "matched_group": matched_group}


# 高風險題配到低風險條目（配錯、分數 0.80）；低風險題答對 0.85；超出範圍題 0.70
JOINT = {
    "low": [rec(0.85, True, True, "low"), rec(0.70, False, False, "low")],
    "high": [rec(0.80, True, False, "low"), rec(0.90, True, True, "high")],
}


def test_evaluate_counts_wrong_in_true_group_using_matched_threshold():
    st = evaluate(JOINT, {"low": 0.75, "high": 0.95})
    assert st["high"]["wrong"] == 1   # 用低風險門檻 0.75 被直接回答，算高風險誤答
    assert st["low"]["wrong"] == 0
    assert st["high"]["clarify"] == 1  # 0.90 < 0.95 沒直接回答；被誤答那題算誤答、不算反問


def test_tune_raises_low_threshold_to_keep_high_risk_wrong_at_zero():
    chosen = tune(JOINT, taus=[0.75, 0.85, 0.9])
    assert chosen["low"]["hi"] == 0.85   # 0.75 會讓高風險題被誤答
    assert chosen["high"]["hi"] == 0.9
    assert evaluate(JOINT, {g: chosen[g]["hi"] for g in chosen})["high"]["wrong"] == 0


def test_tune_none_when_high_risk_wrong_unavoidable():
    groups = {"low": [rec(0.85, True, True, "low")], "high": [rec(0.99, False, False, "high")]}
    assert tune(groups, taus=[0.9, 0.95]) == {"low": None, "high": None}


def test_report_has_counts_and_intervals():
    chosen = {"low": {"hi": 0.85, "lo": 0.7}, "high": {"hi": 0.9, "lo": 0.8}}
    r = report(JOINT, chosen)
    assert (r["high"]["questions"], r["high"]["wrong"], r["high"]["clarify"]) == (2, 0, 1)
    assert r["high"]["wrong_ci95"][0] == 0.0 and r["high"]["wrong_ci95"][1] > 0.5  # 2 題 0 錯，上限仍很高
    assert r["low"]["out_of_scope"] == 1


def test_check_with_rule_counts_actions_by_true_group():
    thresholds = {"low": {"hi": 0.9, "lo": 0.5}, "high": {"hi": 0.9, "lo": 0.5}}
    out = check_with_rule(ENTRIES, QUESTIONS, VECTORS, thresholds)
    assert sum(out["low"][a] for a in ("answer", "clarify", "refuse")) == 3
    assert sum(out["high"][a] for a in ("answer", "clarify", "refuse")) == 1


def test_write_curves_one_row_per_group_and_tau(tmp_path):
    path = tmp_path / "out" / "sweep.csv"
    write_curves(path, score_questions(ENTRIES, QUESTIONS, VECTORS), taus=[0.6, 0.9])
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert [(r["group"], r["tau"]) for r in rows] == [("low", "0.6"), ("low", "0.9"), ("high", "0.6"), ("high", "0.9")]


def test_defect_ratio_subcategories_count_as_same_topic():
    from eval.tune_faq_thresholds import same_topic
    assert same_topic("B1", "B3")       # 占比不同，應對相同
    assert not same_topic("B1", "C1")
    assert not same_topic("A1", None)   # 超出範圍題永遠不算答對


def test_wilson_zero_errors_still_has_upper_bound():
    lo, hi = wilson(0, 20)
    assert lo == 0.0
    assert 0.15 < hi < 0.17  # 20 題 0 錯，上限仍約 16%
    assert wilson(0, 0) == (0.0, 0.0)
