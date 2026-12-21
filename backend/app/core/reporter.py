"""Reporter：把一次執行彙整成報告用的數字。指標公式見規格書 §14。"""
from __future__ import annotations

from collections import Counter

from ..models import CATEGORIES, RunResult, Scenario


def summarize(result: RunResult, scenarios: dict[str, Scenario]) -> dict:
    v = result.verdicts
    n = len(v)
    counts = Counter(x.verdict for x in v)
    by_cat = Counter(x.category for x in v if x.verdict != "pass")
    return {
        "turns": n,
        "pass": counts["pass"],
        "fail": counts["fail"],
        "needs_review": counts["needs_review"],
        "pass_rate": round(counts["pass"] / n, 4) if n else None,
        "by_category": {f"{k} {CATEGORIES.get(k, k)}": c for k, c in sorted(by_cat.items())},
        "scenarios": len({t.scenario_id for t in result.turns}),
    }
