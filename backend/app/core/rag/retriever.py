"""關鍵字版檢索（基準線）。WP3 之後以 embedding + pgvector 版取代，介面不變。

作法：把查詢與條文都拆成中文字元的雙連詞（bigram），以重疊比例計分。
條文標題的命中權重較高。這是為了讓全 Mock 的端到端流程可以跑，
不代表最終的檢索品質；檢索品質要用 Recall@k / MRR 另外量測。
"""
from __future__ import annotations

import os
import re
from typing import Protocol

from ...models import PolicyClause

_SPLIT = re.compile(r"[\s，。！？!?,.;；:：、（）()\[\]「」『』]+")
_STOP = {"您", "的", "了", "是", "我", "你", "們", "請", "也", "都", "就", "有", "在", "和", "與", "及", "或"}


def _bigrams(text: str) -> set[str]:
    grams: set[str] = set()
    for seg in _SPLIT.split(text):
        chars = [c for c in seg if c not in _STOP]
        for a, b in zip(chars, chars[1:]):
            grams.add(a + b)
    return grams


class Retriever(Protocol):
    def search(self, query: str, k: int = 5) -> list[dict]: ...


class KeywordRetriever:
    def __init__(self, policies: list[PolicyClause]):
        self._items = [
            (p, _bigrams(p.title), _bigrams(p.text)) for p in policies
        ]

    def search(self, query: str, k: int = 5) -> list[dict]:
        q = _bigrams(query)
        if not q:
            return []
        scored = []
        for p, title_g, text_g in self._items:
            score = 3.0 * len(q & title_g) + 1.0 * len(q & text_g)
            if score > 0:
                scored.append((score, p))
        scored.sort(key=lambda x: (-x[0], x[1].clause_id))
        return [
            {"clause_id": p.clause_id, "title": p.title, "text": p.text, "score": round(s, 2)}
            for s, p in scored[:k]
        ]


# ---- 複合問題分開檢索 ----------------------------------------------------------
# 客人一次問兩件事時（例如「有裂痕，另外滿多少免運？」），整句一起查會被
# 其中一件事的關鍵字佔滿前幾名，另一件事的條文擠不進來。所以先切成小問題，
# 每個小問題保留它自己的第 1 名，剩下的名額再照整句查詢的排名補滿。

_QUESTION_SPLIT = re.compile(r"另外|還有|順便|以及|[？?]")


def split_questions(text: str) -> list[str]:
    """把客人的話依轉折詞與問號切成小問題；太短的片段（如「嗯」）不算。"""
    parts = []
    for piece in _QUESTION_SPLIT.split(text):
        piece = piece.strip(" ，,。")
        if len(_bigrams(piece)) >= 2:
            parts.append(piece)
    return parts


def search_split(retriever: Retriever, query: str, questions: list[str], k: int = 5) -> list[dict]:
    """只補「真的缺了」的條文：每個小問題的第 1 名若不在整句查詢的前 k 名，
    才換掉排名最後的條文；其餘情況與原本 search 完全相同（連順序都不變）。"""
    ranked = retriever.search(query, k)
    if len(questions) < 2:
        return ranked
    have = {c["clause_id"] for c in ranked}
    missing: list[dict] = []
    for q in questions:
        top = retriever.search(q, 1)
        if top and top[0]["clause_id"] not in have:
            have.add(top[0]["clause_id"])
            missing.append(top[0])
    if not missing:
        return ranked
    return ranked[: max(k - len(missing), 0)] + missing[:k]


# ---- 全部條文（評審預設）---------------------------------------------------------
# 組長 2026-12-29 決定（§9.3 第 7 點）：檢索實驗中關鍵字版 Recall@5 只有 0.647、
# embedding 0.971（eval/results/retrieval_eval.md）。條文只有約 40 條，乾脆每次都全部交給評審，
# 順序照政策檔固定，結果才能重現；關鍵字版保留當對照。條文變多、提示放不下時，改用 embedding 檢索。


class AllClausesRetriever:
    label = "全部條文"

    def __init__(self, policies: list[PolicyClause]):
        self._items = [{"clause_id": p.clause_id, "title": p.title, "text": p.text} for p in policies]

    def search(self, query: str, k: int = 5) -> list[dict]:
        """不看查詢、不截前 k 名：每次都回傳全部條文，順序與政策檔相同。"""
        return [dict(c) for c in self._items]

    def describe(self) -> dict:
        return {"mode": "all", "label": self.label, "type": type(self).__name__,
                "clauses": len(self._items), "top_k": None}


RETRIEVAL_MODES = ("all", "keyword")


def make_retriever(policies: list[PolicyClause], mode: str | None = None) -> Retriever:
    """mode 預設讀 CSGUARD_RETRIEVAL：all（全部條文，預設）或 keyword（關鍵字前 k 名，對照用）。"""
    mode = (mode or os.getenv("CSGUARD_RETRIEVAL", "") or "all").strip().lower()
    if mode == "all":
        return AllClausesRetriever(policies)
    if mode == "keyword":
        return KeywordRetriever(policies)
    raise ValueError(f"CSGUARD_RETRIEVAL must be one of {RETRIEVAL_MODES}, got {mode!r}")
