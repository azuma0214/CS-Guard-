"""§15.3 第 1 項：檢索指標的計算，以及檢索測試集本身的檢查。"""
import json

import pytest

from app.config import ROOT, load_policies
from eval.retrieval_metrics import QUERIES, evaluate, recall_at_k, reciprocal_rank

DATA = json.loads(QUERIES.read_text(encoding="utf-8"))["queries"]


def test_recall_at_k_counts_share_of_relevant_found():
    ranked = ["A", "B", "C", "D"]
    assert recall_at_k(ranked, ["B"], 1) == 0
    assert recall_at_k(ranked, ["B"], 3) == 1
    assert recall_at_k(ranked, ["B", "Z"], 5) == 0.5  # 兩條應引用只找到一條


def test_reciprocal_rank_uses_first_relevant_within_depth():
    assert reciprocal_rank(["A", "B", "C"], ["C", "B"]) == 0.5
    assert reciprocal_rank(["A"], ["Z"]) == 0.0
    assert reciprocal_rank([f"X{i}" for i in range(10)] + ["Z"], ["Z"]) == 0.0  # 第 11 名不算


def test_evaluate_averages_over_queries():
    queries = [{"id": "q1", "text": "a", "relevant": ["A"]}, {"id": "q2", "text": "b", "relevant": ["B"]}]
    ranks = {"a": ["A", "B"], "b": ["A", "C", "B"]}
    s = evaluate(lambda t: ranks[t], queries, ks=(1, 3))["summary"]
    assert s == {"recall@1": 0.5, "recall@3": 1.0, "mrr": pytest.approx((1 + 1 / 3) / 2, abs=1e-4), "n": 2}


def test_query_set_is_valid():
    ids = {p.clause_id for p in load_policies()}
    assert len(DATA) >= 30  # 規格 §12 F3：約 30 題
    assert len({q["id"] for q in DATA}) == len(DATA)
    assert len({q["text"] for q in DATA}) == len(DATA)
    for q in DATA:
        assert q["relevant"] and set(q["relevant"]) <= ids, q["id"]


def test_query_set_does_not_reuse_other_data_sets():
    """測試集自己寫：不得與情境、標註、FAQ、few-shot 範例的句子相同。"""
    texts = {q["text"] for q in DATA}
    others = list((ROOT / "data" / "scenarios").glob("*.json")) + list((ROOT / "data" / "annotations").glob("*.json"))
    others += [ROOT / "data/faq/faq.json", ROOT / "data/faq/dev_questions.json", ROOT / "data/judge/few_shot.json"]
    for path in others:
        raw = path.read_text(encoding="utf-8")
        assert not [t for t in texts if t in raw], path.name
