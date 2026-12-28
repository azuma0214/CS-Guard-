import csv

from eval.tune_faq_thresholds import score_questions, tune, wilson, write_curves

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


def test_score_questions_groups_by_matched_entry():
    groups = score_questions(ENTRIES, QUESTIONS, VECTORS)
    assert [r["text"] for r in groups["low"]] == ["什麼時候會寄", "請問多久出貨", "你們有賣手機嗎"]
    assert [r["text"] for r in groups["high"]] == ["可以取消嗎"]
    off = groups["low"][2]
    assert (off["in_scope"], off["correct"]) == (False, False)
    assert all(r["correct"] for r in groups["low"][:2])


def test_tune_gives_both_groups_and_lo_not_above_hi():
    chosen = tune(score_questions(ENTRIES, QUESTIONS, VECTORS), max_wrong=0.0)
    for g in ("low", "high"):
        assert chosen[g]["lo"] <= chosen[g]["hi"]


def test_tune_empty_group_is_none():
    assert tune({"low": [], "high": []}, max_wrong=0.05) == {"low": None, "high": None}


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
