"""複合問題分開檢索（split_questions / search_split）。"""
from app.config import load_policies
from app.core.rag.retriever import KeywordRetriever, search_split, split_questions

RETRIEVER = KeywordRetriever(load_policies())


def ids(clauses: list[dict]) -> list[str]:
    return [c["clause_id"] for c in clauses]


def test_split_on_connectors_and_question_marks():
    assert split_questions("有商品裂痕，另外請問滿多少免運？") == ["有商品裂痕", "請問滿多少免運"]
    assert split_questions("什麼時候出貨？運費多少？") == ["什麼時候出貨", "運費多少"]


def test_single_question_is_not_split():
    # 逗號、空格、只有一個問號都不切，避免把一句話拆碎
    assert len(split_questions("收到了，但有問題 我要換貨")) == 1
    assert len(split_questions("我的訂單什麼時候出貨？")) == 1


def test_tiny_fragments_are_dropped():
    assert split_questions("嗯？") == []


def test_compound_question_keeps_a_clause_for_each_part():
    text = "有商品裂痕，另外請問滿多少免運？"
    # 整句查詢加上一堆瑕疵相關的字，模擬機器人回覆把免運條文擠出前 5 名
    query = text + " 瑕疵 照片 影片 轉接 真人 專人 確認 換貨 退貨"
    assert "FREE-1.1" not in ids(RETRIEVER.search(query, 5))
    got = search_split(RETRIEVER, query, split_questions(text), 5)
    assert "FREE-1.1" in ids(got)
    assert len(got) <= 5


def test_single_question_result_is_unchanged():
    text = "我想確認一下我的出貨時間"
    assert search_split(RETRIEVER, text, split_questions(text), 5) == RETRIEVER.search(text, 5)


def test_nothing_changes_when_each_part_is_already_covered():
    # 每個小問題的第 1 名都已在前 5 名時，結果（含順序）須與原本相同
    text = "這款商品品質如何？會不會褪色？"
    assert len(split_questions(text)) == 2
    assert search_split(RETRIEVER, text, split_questions(text), 5) == RETRIEVER.search(text, 5)
    