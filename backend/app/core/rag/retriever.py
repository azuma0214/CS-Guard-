"""關鍵字版檢索（基準線）。WP3 之後以 embedding + pgvector 版取代，介面不變。

作法：把查詢與條文都拆成中文字元的雙連詞（bigram），以重疊比例計分。
條文標題的命中權重較高。這是為了讓全 Mock 的端到端流程可以跑，
不代表最終的檢索品質；檢索品質要用 Recall@k / MRR 另外量測。
"""
from __future__ import annotations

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
