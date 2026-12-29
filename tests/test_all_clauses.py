"""§9.3 第 7 點（12/29 決定）：評審每次都收到全部條文、順序固定；關鍵字版保留當對照。"""
import pytest

from app.config import load_policies
from app.core.rag.retriever import AllClausesRetriever, KeywordRetriever, make_retriever, search_split

POLICIES = load_policies()
ORDER = [p.clause_id for p in POLICIES]


def test_all_clauses_ignores_query_and_k_and_keeps_file_order():
    r = AllClausesRetriever(POLICIES)
    for query, k in [("我要退貨", 5), ("", 1), ("完全無關的句子", 50)]:
        assert [c["clause_id"] for c in r.search(query, k=k)] == ORDER
    assert all(set(c) == {"clause_id", "title", "text"} for c in r.search("x"))


def test_all_clauses_returns_copies():
    r = AllClausesRetriever(POLICIES)
    r.search("x")[0]["text"] = "改掉"
    assert r.search("x")[0]["text"] == POLICIES[0].text


def test_search_split_keeps_every_clause():
    r = AllClausesRetriever(POLICIES)
    got = search_split(r, "可以退貨嗎？也想改地址", ["可以退貨嗎？", "也想改地址"])
    assert [c["clause_id"] for c in got] == ORDER


def test_describe_records_all_clauses():
    d = AllClausesRetriever(POLICIES).describe()
    assert d["mode"] == "all" and d["label"] == "全部條文" and d["clauses"] == len(POLICIES)


def test_make_retriever_default_env_and_invalid(monkeypatch):
    monkeypatch.delenv("CSGUARD_RETRIEVAL", raising=False)
    assert isinstance(make_retriever(POLICIES), AllClausesRetriever)
    monkeypatch.setenv("CSGUARD_RETRIEVAL", " Keyword ")
    assert isinstance(make_retriever(POLICIES), KeywordRetriever)
    assert isinstance(make_retriever(POLICIES, "all"), AllClausesRetriever)  # 參數優先於環境變數
    with pytest.raises(ValueError):
        make_retriever(POLICIES, "embedding")
