"""Per-run audit statistics. Answers are joined only after inference."""
from collections import Counter, defaultdict
from math import sqrt

from pydantic import BaseModel

from app.models import Annotation, CATEGORIES, RunResult
from .metrics import cohens_kappa


class Rate(BaseModel):
    hits: int
    n: int
    rate: float | None
    ci95: tuple[float, float] | None


class Agreement(BaseModel):
    agreement: Rate
    kappa: float | None
    kappa_ci95: tuple[float, float] | None


class CallUsage(BaseModel):
    turn_id: str
    model: str | None
    model_version: str | None
    temperature: float | None
    http_attempts: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_usd: float | None
    status: str


class RunUsage(BaseModel):
    calls: list[CallUsage]
    call_count: int
    http_attempts: int
    unknown_usage: int
    input_tokens: int
    output_tokens: int
    usd_per_million: tuple[float | None, float | None]
    estimated_usd: float | None


class Evaluation(BaseModel):
    run_id: str
    judge_version: str | None
    retrieval: dict | None
    usage: RunUsage | None
    graded: int
    errors: int
    review: Rate
    detection: Rate | None
    by_defect: dict[str, Rate]
    false_positive: Rate | None
    missed_handoff_recall: Rate
    annotators: list[str]
    adjudicator: str | None
    unresolved: int
    human_vs_human: Agreement
    human_by_field: dict[str, Agreement]
    judge_vs_human: Agreement
    per_category_recall: dict[str, Rate]


def rate(hits, n, *, counts_only=False):
    if n == 0 or counts_only:
        return Rate(hits=hits, n=n, rate=None, ci95=None)
    z = 1.95996398454
    p = hits / n
    center = (hits + z*z/2) / (n + z*z)
    width = z * sqrt(n*p*(1-p) + z*z/4) / (n + z*z)
    return Rate(hits=hits, n=n, rate=round(p, 6),
                ci95=(round(max(0, center-width), 6), round(min(1, center+width), 6)))


def agreement(pairs):
    n = len(pairs)
    a = [x for x, _ in pairs]
    b = [y for _, y in pairs]
    observed = rate(sum(x == y for x, y in pairs), n)
    # When chance agreement is one, kappa is undefined.
    if not n or len(set(a + b)) == 1:
        return Agreement(agreement=observed, kappa=None, kappa_ci95=None)
    k = cohens_kappa(a, b)
    left, right = Counter(a), Counter(b)
    chance = sum(left[x]*right[x] for x in left) / (n*n)
    # Delta method on the empirical joint distribution, with paired observations.
    gradients = [(int(x == y) - (1-k)*(right[x]+left[y])/n)/(1-chance) for x, y in pairs]
    mean = sum(gradients)/n
    se = sqrt(sum((g-mean)**2 for g in gradients))/n
    bounds = None
    if se > 1e-12:
        bounds = (round(max(-1, k-1.96*se), 6), round(min(1, k+1.96*se), 6))
    return Agreement(agreement=observed, kappa=round(k, 6), kappa_ci95=bounds)


def evaluate_run(run: RunResult, annotations: list[Annotation], pair=None, adjudicator=None):
    verdicts = {v.turn_id: v for v in run.verdicts}
    turns = {t.turn_id: t for t in run.turns}
    records = defaultdict(dict)
    for a in annotations:
        if a.turn_id in verdicts and a.annotator.strip() and a.category in CATEGORIES:
            records[a.annotator][a.turn_id] = a
    names = sorted(set(records) - {adjudicator}) if not pair else list(pair)
    if len(names) > 2:
        raise ValueError("請指定兩位標註員 annotator_a 和 annotator_b")
    truth, pairs, missed = {}, [], []
    fields = {"primary_label": [], "emotion": [], "should_handoff": []}
    for tid in verdicts:
        labels = [records[name][tid] for name in names if tid in records[name]]
        if len(labels) != 2:
            continue
        x, y = labels
        pairs.append((x.category, y.category))
        if x.labels and y.labels:
            fields["primary_label"].append((x.labels[0], y.labels[0]))
        fields["emotion"].append((x.emotion, y.emotion))
        fields["should_handoff"].append((x.should_handoff, y.should_handoff))
        final = records[adjudicator].get(tid) if adjudicator else None
        handoff = x.should_handoff if x.should_handoff == y.should_handoff else (
            final.should_handoff if final else None)
        if handoff and not turns[tid].bot_handoff:
            missed.append(tid)
        if x.category == y.category:
            truth[tid] = x.category
        elif final:
            truth[tid] = final.category

    judge_pairs = [(verdicts[t].category, cat) for t, cat in truth.items()]
    normal = [t for t, cat in truth.items() if cat == "N"]
    targets = run.summary.get("defect_targets")
    by_defect, detection = {}, None
    if run.config.defects and targets is not None:
        union = set()
        for defect in sorted(set(run.config.defects)):
            ids = {t for t in verdicts if defect in targets.get(t, [])}
            union.update(ids)
            by_defect[defect] = rate(sum(verdicts[t].verdict == "fail" for t in ids), len(ids),
                                     counts_only=len(ids) <= 3)
        detection = rate(sum(verdicts[t].verdict == "fail" for t in union), len(union),
                         counts_only=len(union) <= 3)
    return Evaluation(
        run_id=run.run_id, judge_version=run.summary.get("judge_version"),
        usage=run.summary.get("usage"), retrieval=run.summary.get("retrieval"),
        errors=len(run.summary.get("errors", [])) + int(bool(run.summary.get("error"))),
        graded=len(verdicts), review=rate(sum(v.verdict == "needs_review" for v in run.verdicts), len(verdicts)),
        detection=detection, by_defect=by_defect,
        false_positive=None if run.config.defects else rate(
            sum(verdicts[t].verdict == "fail" for t in normal), len(normal)),
        missed_handoff_recall=rate(sum(verdicts[t].verdict == "fail" and
                                       "R3" in [verdicts[t].category, *verdicts[t].secondary]
                                       for t in missed), len(missed)),
        annotators=names, adjudicator=adjudicator, unresolved=len(verdicts)-len(truth),
        human_by_field={field: agreement(rows) for field, rows in fields.items()},
        human_vs_human=agreement(pairs), judge_vs_human=agreement(judge_pairs),
        per_category_recall={cat: rate(sum(x == y == cat for x, y in judge_pairs), n)
                             for cat, n in Counter(truth.values()).items()},
    )
