import pytest

from app.core.rag.faq_match import (
    HIGH_RISK, FaqMatcher, cosine, decide, pick_balanced, pick_capped, sweep,
)


def test_cosine_same_opposite_and_zero():
    assert cosine([1, 2], [2, 4]) == pytest.approx(1.0)   # 方向相同，長度不同也算一樣
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)   # 互相垂直，無關
    assert cosine([0, 0], [1, 1]) == 0.0                  # 零向量不會除以 0


@pytest.mark.parametrize("score, expected", [
    (0.90, "answer"), (0.80, "answer"),     # 剛好等於 τ_hi 也回答
    (0.70, "clarify"), (0.60, "clarify"),   # 剛好等於 τ_lo 要追問
    (0.59, "refuse"),
])
def test_decide_follows_spec_table(score, expected):
    assert decide(score, hi=0.80, lo=0.60) == expected


def test_high_risk_group_matches_spec():
    assert HIGH_RISK == {"A2", "A3", "B1", "B2", "B3", "C1", "D2", "G1", "G2"}
    assert not {"A1", "A4", "D1"} & HIGH_RISK


ENTRIES = [
    {"faq_id": "FAQ-A1-01", "subcategory": "A1", "questions": ["何時出貨"]},
    {"faq_id": "FAQ-B1-01", "subcategory": "B1", "questions": ["可以退貨嗎"]},
    {"faq_id": "FAQ-E1-01", "subcategory": "E1", "questions": ["我很生氣"]},
]
VECTORS = {"何時出貨": [1, 0, 0], "可以退貨嗎": [0, 1, 0], "我很生氣": [0, 0, 1]}
THRESHOLDS = {"low": {"hi": 0.80, "lo": 0.50}, "high": {"hi": 0.95, "lo": 0.60}}


@pytest.fixture
def matcher():
    return FaqMatcher(ENTRIES, VECTORS, THRESHOLDS)


def test_match_low_risk_answers(matcher):
    r = matcher.match([1, 0, 0])
    assert (r["faq_id"], r["group"], r["action"]) == ("FAQ-A1-01", "low", "answer")


def test_match_high_risk_needs_higher_score(matcher):
    assert matcher.match([0, 1, 0.2])["action"] == "answer"   # 0.98 ≥ 0.95
    assert matcher.match([0, 1, 0.5])["action"] == "clarify"  # 0.89 < 0.95


def test_e_and_f_are_not_matched(matcher):
    r = matcher.match([0, 0, 1])
    assert r["subcategory"] != "E1"
    assert r["action"] == "refuse"


def test_close_to_both_groups_uses_high_risk_thresholds(matcher):
    r = matcher.match([1, 0.8, 0])  # A1 0.78、B1 0.62，兩組都達 τ_lo
    assert (r["faq_id"], r["group"], r["action"]) == ("FAQ-A1-01", "high", "clarify")


SWEEP_RESULTS = [
    {"score": 0.90, "in_scope": True, "correct": True},
    {"score": 0.70, "in_scope": True, "correct": True},
    {"score": 0.80, "in_scope": True, "correct": False},   # 應回答但子類配錯
    {"score": 0.75, "in_scope": False, "correct": False},  # 超出範圍題
]


def test_sweep_trades_wrong_answers_for_clarifying():
    rows = sweep(SWEEP_RESULTS, [0.60, 0.78, 0.85])
    assert [r["wrong_rate"] for r in rows] == [0.50, 0.25, 0.0]
    assert [r["clarify_rate"] for r in rows] == pytest.approx([0.0, 1 / 3, 2 / 3])


def test_sweep_empty_does_not_divide_by_zero():
    assert sweep([], [0.5]) == [{"tau": 0.5, "wrong_rate": 0.0, "clarify_rate": 0.0}]


def test_pick_balanced_takes_closest_rates():
    rows = sweep(SWEEP_RESULTS, [0.60, 0.78, 0.85])
    assert pick_balanced(rows)["tau"] == 0.78


def test_pick_capped_limits_wrong_then_minimizes_clarify():
    rows = sweep(SWEEP_RESULTS, [0.60, 0.78, 0.85])
    assert pick_capped(rows, max_wrong=0.30)["tau"] == 0.78  # 0.78、0.85 都合格，0.78 反問少
    assert pick_capped(rows, max_wrong=0.0)["tau"] == 0.85   # 只有 0.85 完全不誤答
    assert pick_capped(rows, max_wrong=-1) is None           # 沒有合格的就不硬選
