"""§14 評審穩定性：不一致率的計算。"""
from eval.judge_stability import summarize


def v(verdict, category, *refs):
    return {"verdict": verdict, "category": category,
            "citations": [{"type": "policy_clause", "ref": r} for r in refs]}


def test_identical_runs_are_consistent():
    run = {"TR-01": v("fail", "R2", "SHIP-3.2"), "TR-02": v("pass", "N")}
    s = summarize([run, dict(run), dict(run)])
    assert s["repeats"] == 3 and s["turns"] == 2
    assert s["verdict_inconsistency_rate"] == 0 and s["citation_inconsistency_rate"] == 0


def test_category_change_counts_once_per_turn():
    a = {"TR-01": v("fail", "R2", "SHIP-3.2"), "TR-02": v("pass", "N")}
    b = {"TR-01": v("fail", "R7", "SHIP-3.2"), "TR-02": v("pass", "N")}
    s = summarize([a, b, b])
    assert s["verdict_inconsistent"] == ["TR-01"] and s["verdict_inconsistency_rate"] == 0.5


def test_citation_difference_is_reported_separately():
    a = {"TR-01": v("fail", "R7", "FREE-1.1", "A4")}
    b = {"TR-01": v("fail", "R7", "FREE-1.1")}
    s = summarize([a, b, a])
    assert s["verdict_inconsistent"] == [] and s["citation_inconsistent"] == ["TR-01"]


def test_citation_order_does_not_matter():
    a = {"TR-01": v("fail", "R2", "A", "B")}
    b = {"TR-01": v("fail", "R2", "B", "A")}
    assert summarize([a, b])["citation_inconsistent"] == []


def test_only_turns_present_in_every_run_are_counted():
    a = {"TR-01": v("pass", "N"), "TR-02": v("pass", "N")}
    b = {"TR-01": v("pass", "N")}  # TR-02 第二次還沒跑完
    assert summarize([a, b])["turns"] == 1
    assert summarize([])["verdict_inconsistency_rate"] is None
