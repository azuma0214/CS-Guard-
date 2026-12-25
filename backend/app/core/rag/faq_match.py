"""§5.6 FAQ 相似度比對：客戶訊息 → 最像的 FAQ → 回答／追問／不回答。"""
import json
import math
from pathlib import Path

HIGH_RISK = {"A2", "A3", "B1", "B2", "B3", "C1", "D2", "G1", "G2"}


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def decide(score: float, hi: float, lo: float) -> str:
    if score >= hi:
        return "answer"
    if score >= lo:
        return "clarify"
    return "refuse"


def sweep(results: list[dict], taus: list[float]) -> list[dict]:
    """每題：score、in_scope（是否應回答題）、correct（最像的子類對不對）。"""
    total = len(results)
    in_scope = sum(r["in_scope"] for r in results)
    rows = []
    for tau in taus:
        wrong = sum(1 for r in results if r["score"] >= tau and not (r["in_scope"] and r["correct"]))
        not_answered = sum(1 for r in results if r["in_scope"] and r["score"] < tau)
        rows.append({
            "tau": tau,
            "wrong_rate": wrong / total if total else 0.0,
            "clarify_rate": not_answered / in_scope if in_scope else 0.0,
        })
    return rows


def pick_balanced(rows: list[dict]) -> dict:
    """低風險組：誤答率與反問率最接近的點；一樣接近時取兩者加總較小的。"""
    return min(rows, key=lambda r: (abs(r["wrong_rate"] - r["clarify_rate"]),
                                    r["wrong_rate"] + r["clarify_rate"]))


def pick_capped(rows: list[dict], max_wrong: float) -> dict | None:
    """高風險組：誤答率不超過 max_wrong 的門檻中，反問最少的；都超過就回傳 None。"""
    ok = [r for r in rows if r["wrong_rate"] <= max_wrong]
    if not ok:
        return None
    return min(ok, key=lambda r: (r["clarify_rate"], r["wrong_rate"]))


class FaqMatcher:
    """vectors：事先算好的向量，key 是問句文字（測試時不呼叫外部服務）。"""

    def __init__(self, entries: list[dict], vectors: dict[str, list[float]], thresholds: dict):
        self.rows = [
            (e, vectors[q])
            for e in entries
            if e["subcategory"][0] not in "EF"  # E、F 類不以相似度判定
            for q in e["questions"]
        ]
        self.thresholds = thresholds

    def match(self, query_vec: list[float]) -> dict:
        best = {}  # 每組最像的 (分數, 條目)
        for e, v in self.rows:
            group = "high" if e["subcategory"] in HIGH_RISK else "low"
            s = cosine(query_vec, v)
            if group not in best or s > best[group][0]:
                best[group] = (s, e)
        score, entry = max(best.values(), key=lambda x: x[0])
        group = "high" if entry["subcategory"] in HIGH_RISK else "low"
        # 兩組都接近（各自達到追問門檻）時，用高風險組的門檻
        if len(best) == 2 and all(best[g][0] >= self.thresholds[g]["lo"] for g in best):
            group = "high"
        t = self.thresholds[group]
        return {
            "faq_id": entry["faq_id"],
            "subcategory": entry["subcategory"],
            "score": round(score, 4),
            "group": group,
            "action": decide(score, t["hi"], t["lo"]),
        }


def build_vectors(texts: list[str], embed, cache: dict | None = None) -> dict[str, list[float]]:
    """只把還沒算過的句子送去 embed，省額度；重複的句子只算一次。"""
    vectors = dict(cache or {})
    todo = [t for t in dict.fromkeys(texts) if t not in vectors]
    if todo:
        vectors.update(zip(todo, embed(todo)))
    return vectors


def save_vectors(path, model: str, vectors: dict) -> None:
    data = {"model": model, "vectors": vectors}
    Path(path).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load_vectors(path, model: str) -> dict:
    """檔案不存在，或是用別的模型算的，就回傳空的（不同模型的向量不能混用）。"""
    p = Path(path)
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return data["vectors"] if data.get("model") == model else {}
