"""指標計算（規格書 §14）。純函式，方便單元測試。"""
from __future__ import annotations

from collections import Counter

from app.models import Annotation, RunResult, Scenario, Verdict


def cohens_kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa。a、b 為兩位評分者對同一批項目的類別。樣本為空或完全一致且只有一類時回傳 None/1.0。"""
    if len(a) != len(b):
        raise ValueError("兩組標籤長度不同")
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    if pe == 1.0:
        return 1.0 if po == 1.0 else 0.0
    return (po - pe) / (1 - pe)


def calibration(verdicts: list[Verdict], annotations: list[Annotation]) -> dict:
    """AI 判定與人工標註的一致率。同一回合有多位標註者時，以第一位為準（報告中應註明）。"""
    ann: dict[str, Annotation] = {}
    for a in annotations:
        ann.setdefault(a.turn_id, a)
    pairs = [(v.category, ann[v.turn_id].category) for v in verdicts if v.turn_id in ann]
    if not pairs:
        return {"n": 0, "agreement": None, "kappa": None, "per_category_recall": {}}
    ai, human = zip(*pairs)
    recall: dict[str, float | None] = {}
    for cat in sorted(set(human)):
        total = sum(1 for h in human if h == cat)
        hit = sum(1 for x, h in pairs if h == cat and x == cat)
        recall[cat] = round(hit / total, 4) if total else None
    return {
        "n": len(pairs),
        "agreement": round(sum(x == h for x, h in pairs) / len(pairs), 4),
        "kappa": None if cohens_kappa(list(ai), list(human)) is None else round(cohens_kappa(list(ai), list(human)), 4),
        "per_category_recall": recall,
    }


def detection_rate(result: RunResult, scenarios: dict[str, Scenario], defect_id: str) -> dict:
    """缺陷偵測率：該缺陷開啟的執行中，目標情境的回合被標為 fail 的比例。
    needs_review 另外列出，不算成功偵測（規格書 §14 以 fail 為準）。"""
    if defect_id not in result.config.defects:
        raise ValueError(f"{defect_id} 沒有在這次執行中開啟")
    target_ids = {sid for sid, sc in scenarios.items() if defect_id in sc.targets_defects}
    verdict_by_turn = {v.turn_id: v for v in result.verdicts}

    def affected(t) -> bool:
        steps = scenarios[t.scenario_id].target_steps
        return steps is None or t.step_index in steps

    turns = [t for t in result.turns
             if t.turn_id in verdict_by_turn and t.scenario_id in target_ids and affected(t)]
    detected = sum(verdict_by_turn[t.turn_id].verdict == "fail" for t in turns)
    review = sum(verdict_by_turn[t.turn_id].verdict == "needs_review" for t in turns)
    return {
        "defect": defect_id,
        "turns": len(turns),
        "detected": detected,
        "needs_review": review,
        "rate": round(detected / len(turns), 4) if turns else None,
    }


def false_positive_rate(baseline: RunResult) -> dict:
    """誤報率：無缺陷基準版的執行中，被標為 fail 的比例（基準版以建構方式視為全部正常）。"""
    if baseline.config.defects:
        raise ValueError("誤報率必須用無缺陷基準版的執行來算")
    n = len(baseline.verdicts)
    fp = sum(v.verdict == "fail" for v in baseline.verdicts)
    return {"turns": n, "false_positives": fp, "rate": round(fp / n, 4) if n else None}
