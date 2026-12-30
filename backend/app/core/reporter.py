"""Run-level metrics and evidence for the risk report."""
from __future__ import annotations

from collections import Counter

from ..models import (
    CATEGORIES, INTENTS, LEGACY_INTENT_TO_CODE, Annotation, ReportCase,
    RunReport, RunResult, Scenario, Turn,
)

# Use the high-risk intent group from §5.6, independent of verdict category.
HIGH_RISK = {"A2", "A3", "B1", "B2", "B3", "C1", "D2", "G1", "G2"}
LEGACY_NAMES = {name: LEGACY_INTENT_TO_CODE[f"I{i}"] for i, name in enumerate(INTENTS, 1)}


def _risk_labels(turn: Turn, scenarios: dict[str, Scenario]) -> list[str]:
    scenario = scenarios.get(turn.scenario_id)
    if not scenario or not 0 <= turn.step_index < len(scenario.steps):
        return []
    expected = scenario.steps[turn.step_index].expected
    codes = expected.labels or [
        LEGACY_NAMES.get(i, LEGACY_INTENT_TO_CODE.get(i, i)) for i in expected.intents
    ]
    return sorted(HIGH_RISK.intersection(codes))


def _metrics(result: RunResult) -> dict:
    n = len(result.verdicts)
    counts = Counter(x.verdict for x in result.verdicts)
    by_cat = Counter(x.category for x in result.verdicts if x.verdict != "pass")

    def rate(key: str) -> float | None:
        return round(counts[key] / n, 4) if n else None

    return {
        "turns": n,
        "pass": counts["pass"],
        "fail": counts["fail"],
        "needs_review": counts["needs_review"],
        "pass_rate": rate("pass"),
        "fail_rate": rate("fail"),
        "review_rate": rate("needs_review"),
        "by_category": {f"{k} {CATEGORIES.get(k, k)}": c for k, c in sorted(by_cat.items())},
    }


def summarize(result: RunResult, scenarios: dict[str, Scenario]) -> dict:
    # Persist the classification so editing a scenario cannot change past reports.
    return {
        **_metrics(result),
        "scenarios": len({t.scenario_id for t in result.turns}),
        "high_risk_labels": {
            t.turn_id: labels for t in result.turns if (labels := _risk_labels(t, scenarios))
        },
    }


def build_report(result: RunResult, scenarios: dict[str, Scenario], annotations: list[Annotation]) -> RunReport:
    metrics = _metrics(result)
    turns = {t.turn_id: t for t in result.turns}
    counts = Counter(a.turn_id for a in annotations)
    citations = Counter(c.type for v in result.verdicts for c in v.citations)
    saved = result.summary.get("high_risk_labels")
    cases = []
    for verdict in result.verdicts:
        if verdict.verdict == "pass":
            continue
        turn = turns[verdict.turn_id]
        labels = saved.get(turn.turn_id, []) if saved is not None else _risk_labels(turn, scenarios)
        cases.append(ReportCase(turn=turn, verdict=verdict, high_risk_labels=labels,
                                annotation_count=counts[turn.turn_id]))
    # Read only the recorded judge calls, never the current environment or full usage log.
    calls = (result.summary.get("usage") or {}).get("calls", [])
    models = [c.get("model_version") or c.get("model") for c in calls]
    return RunReport(
        judge_models=list(dict.fromkeys(m for m in models if m)),
        judge_version=result.summary.get("judge_version"),
        run_id=result.run_id, status=result.status,
        passed=metrics.pop("pass"), failed=metrics.pop("fail"), **metrics,
        citation_counts={kind: citations[kind] for kind in ("policy_clause", "order_field", "response_rule")},
        cases=cases,
        high_risk_turn_ids=[c.turn.turn_id for c in cases if c.high_risk_labels],
        review_turn_ids=[c.turn.turn_id for c in cases if c.verdict.verdict == "needs_review"],
        errors=result.summary.get("errors", []), execution_error=result.summary.get("error"),
    )
