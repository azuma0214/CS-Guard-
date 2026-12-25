"""§5.6 FAQ 相似度比對：客戶訊息 → 最像的 FAQ → 回答／追問／不回答。"""
import math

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
