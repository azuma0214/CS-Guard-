"""§5.6 用開發題目選 FAQ 相似度門檻：算向量 → 比對 → 掃門檻 → 輸出門檻檔與曲線資料。

用法：
    python eval/tune_faq_thresholds.py --dry-run     # 只算要送幾句去轉向量，不呼叫 API
    python eval/tune_faq_thresholds.py               # 真的跑：缺的向量才送，算完存檔
    python eval/tune_faq_thresholds.py --max-wrong-high 1   # 允許高風險誤答 1 題（預設 0）

輸入：
    data/faq/faq.json            FAQ 條目：[{"faq_id", "label", "questions": [...]}]
    data/faq/dev_questions.json  開發題目：[{"text", "subcategory"}]；超出範圍題 subcategory 為 null
輸出：
    data/faq/vectors.json        事先算好的向量（含模型名稱；測試時讀這個，不呼叫外部服務）
    data/faq/thresholds.json     兩組的 τ_hi、τ_lo，給 ShopBot 用；附開發題目的題數、誤答、反問與 95% 區間
    eval/out/faq_sweep.csv       每個門檻的誤答率與反問率，畫曲線、寫報告用

選法（組長 12/28）：
- 依題目「真正的類別」分組；高風險題被配到低風險條目而被直接回答，算高風險誤答。
  超出範圍題沒有類別，算在比對到的那組。
- 每題用「比對到的那組」的 τ_hi 決定是否直接回答，所以兩組的 τ_hi 互相影響，要一起掃。
- 高風險組誤答必須 0 題；符合的組合中，高風險反問最少，再取低風險誤答率與反問率最接近的。
- τ_lo 各組另外取平衡點（追問會確認子類，所以只看「超出範圍沒被拒絕」與「應回答被拒絕」），
  候選值必須小於 τ_hi（§5.6：一定要留追問這一段）。

開發題目不可取自評估集（§5.6）。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.adapters.llm.factory import load_dotenv, make_llm  # noqa: E402
from app.core.rag.faq_match import (  # noqa: E402
    HIGH_RISK, FaqMatcher, build_vectors, load_vectors, pick_balanced, save_vectors, sweep,
)

DEFAULT_EMBED_MODEL = "gemini-embedding-001"
TAUS = [round(0.50 + i * 0.01, 2) for i in range(50)]  # 0.50 到 0.99
# 調門檻時不套「兩組都接近」規則：lo 設成不可能達到，每題就歸入最像條目所屬的組
NO_RULE = {"low": {"hi": 2.0, "lo": 2.0}, "high": {"hi": 2.0, "lo": 2.0}}
DEFECT = {"B1", "B2", "B3"}  # 只差在瑕疵占比，占比取自訂單、不影響應對（§5.2），比對時視為同一主題


def same_topic(a: str | None, b: str | None) -> bool:
    return a == b or (a in DEFECT and b in DEFECT)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """k/n 的 95% 信賴區間（Wilson）；題數少或 0 錯時比一般公式準。"""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    center = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, center - half), min(1.0, center + half))


def risk_group(subcategory: str) -> str:
    return "high" if subcategory in HIGH_RISK else "low"


def score_questions(entries: list[dict], questions: list[dict], vectors: dict) -> dict[str, list[dict]]:
    """每題比對最像的 FAQ。依題目真正的類別分組；超出範圍題沒有類別，依比對到的條目分組。
    matched_group 是實際套用哪一組門檻（比對到的條目所屬的組）。"""
    matcher = FaqMatcher(entries, vectors, NO_RULE)
    groups: dict[str, list[dict]] = {"low": [], "high": []}
    for q in questions:
        r = matcher.match(vectors[q["text"]])
        expected = q.get("subcategory")
        groups[risk_group(expected) if expected else r["group"]].append({
            "text": q["text"],
            "score": r["score"],
            "in_scope": expected is not None,
            "correct": same_topic(r["subcategory"], expected),
            "matched": r["faq_id"],
            "matched_group": r["group"],
        })
    return groups


def rate(k: int, n: int) -> float:
    return k / n if n else 0.0


def evaluate(groups: dict[str, list[dict]], hi: dict[str, float]) -> dict[str, dict]:
    """給定兩組 τ_hi，算每組的題數、誤答（直接回答但不該答或答錯）、反問（應回答但沒直接回答）。"""
    stats = {}
    for g, results in groups.items():
        answered = [r["score"] >= hi[r["matched_group"]] for r in results]
        stats[g] = {
            "n": len(results),
            "wrong": sum(a and not (r["in_scope"] and r["correct"]) for r, a in zip(results, answered)),
            "in_scope": sum(r["in_scope"] for r in results),
            "clarify": sum(r["in_scope"] and not a for r, a in zip(results, answered)),
        }
    return stats


def pick_lo(results: list[dict], taus: list[float]) -> float:
    return pick_balanced(sweep([{**r, "correct": True} for r in results], taus))["tau"]


def tune(groups: dict[str, list[dict]], max_wrong_high: int = 0, taus: list[float] = TAUS) -> dict:
    """兩組 τ_hi 一起掃，高風險誤答不超過 max_wrong_high 題；選不出來（或有一組沒題目）回傳 None。"""
    if not groups["low"] or not groups["high"]:
        return {"low": None, "high": None}
    best = None
    for t_low in taus:
        for t_high in taus:
            hi = {"low": t_low, "high": t_high}
            st = evaluate(groups, hi)
            if st["high"]["wrong"] > max_wrong_high:
                continue
            lw = rate(st["low"]["wrong"], st["low"]["n"])
            lc = rate(st["low"]["clarify"], st["low"]["in_scope"])
            hc = rate(st["high"]["clarify"], st["high"]["in_scope"])
            key = (hc, abs(lw - lc), lw + lc, -t_high, -t_low)  # 最後兩項：一樣好時取較高（較保守）的門檻
            if best is None or key < best[0]:
                best = (key, hi)
    if best is None:
        return {"low": None, "high": None}
    hi = best[1]
    return {g: {"hi": hi[g], "lo": pick_lo(groups[g], [t for t in taus if t < hi[g]])} for g in hi}


def report(groups: dict[str, list[dict]], chosen: dict) -> dict:
    """選定門檻下每組的題數、誤答、反問，附 Wilson 95% 區間（題數少，0 錯也不代表錯誤率是 0）。"""
    st = evaluate(groups, {g: chosen[g]["hi"] for g in chosen})
    out = {}
    for g, s in st.items():
        out[g] = {
            "questions": s["n"],
            "in_scope": s["in_scope"],
            "out_of_scope": s["n"] - s["in_scope"],
            "wrong": s["wrong"],
            "wrong_rate": round(rate(s["wrong"], s["n"]), 4),
            "wrong_ci95": [round(x, 4) for x in wilson(s["wrong"], s["n"])],
            "clarify": s["clarify"],
            "clarify_rate": round(rate(s["clarify"], s["in_scope"]), 4),
            "clarify_ci95": [round(x, 4) for x in wilson(s["clarify"], s["in_scope"])],
        }
    return out


def check_with_rule(entries: list[dict], questions: list[dict], vectors: dict, thresholds: dict) -> dict:
    """用選好的門檻、套上「兩組都接近時用高風險門檻」規則，實際跑一次 FaqMatcher，依真正的組統計。"""
    matcher = FaqMatcher(entries, vectors, thresholds)
    out = {g: {"answer": 0, "clarify": 0, "refuse": 0, "wrong_answer": 0} for g in ("low", "high")}
    for q in questions:
        r = matcher.match(vectors[q["text"]])
        expected = q.get("subcategory")
        g = risk_group(expected) if expected else risk_group(r["subcategory"])
        out[g][r["action"]] += 1
        if r["action"] == "answer" and not (expected and same_topic(r["subcategory"], expected)):
            out[g]["wrong_answer"] += 1
    return out


def write_curves(path: Path, groups: dict[str, list[dict]], taus: list[float] = TAUS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group", "tau", "wrong_rate", "clarify_rate"])
        for g, results in groups.items():
            for row in sweep(results, taus):
                w.writerow([g, row["tau"], round(row["wrong_rate"], 4), round(row["clarify_rate"], 4)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--faq", type=Path, default=ROOT / "data/faq/faq.json")
    ap.add_argument("--questions", type=Path, default=ROOT / "data/faq/dev_questions.json")
    ap.add_argument("--vectors", type=Path, default=ROOT / "data/faq/vectors.json")
    ap.add_argument("--out", type=Path, default=ROOT / "data/faq/thresholds.json")
    ap.add_argument("--csv", type=Path, default=ROOT / "eval/out/faq_sweep.csv")
    ap.add_argument("--max-wrong-high", type=int, default=0, help="高風險組誤答題數上限（組長：0）")
    ap.add_argument("--dry-run", action="store_true", help="只算要送幾句，不呼叫 API")
    args = ap.parse_args()

    load_dotenv()
    model = os.environ.get("LLM_EMBED_MODEL") or DEFAULT_EMBED_MODEL
    entries = json.loads(args.faq.read_text(encoding="utf-8"))
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    faq_texts = {t for e in entries for t in e["questions"]}
    overlap = [q["text"] for q in questions if q["text"] in faq_texts]
    if overlap:
        print(f"注意：{len(overlap)} 題開發題目與 FAQ 標準問法一字不差，門檻會被高估：{overlap[:5]}")
    texts = [t for e in entries for t in e["questions"]] + [q["text"] for q in questions]

    cached = load_vectors(args.vectors, model)
    todo = [t for t in dict.fromkeys(texts) if t not in cached]
    print(f"模型 {model}：共 {len(set(texts))} 句，已有向量 {len(set(texts)) - len(todo)} 句，"
          f"要送 {len(todo)} 句（{-(-len(todo) // 100)} 次呼叫）")
    if args.dry_run:
        return 0
    if todo:
        vectors = build_vectors(texts, make_llm().embed, cached)
        save_vectors(args.vectors, model, vectors)
    else:
        vectors = cached

    groups = score_questions(entries, questions, vectors)
    chosen = tune(groups, args.max_wrong_high)
    write_curves(args.csv, groups)

    if None in chosen.values():
        print("選不出門檻（有一組沒有題目，或每種組合高風險都有誤答），不寫門檻檔。")
        return 1
    dev = report(groups, chosen)
    rule = check_with_rule(entries, questions, vectors, chosen)
    for g in ("low", "high"):
        d = dev[g]
        print(f"{g}：{chosen[g]}｜{d['questions']} 題（應回答 {d['in_scope']}、超出範圍 {d['out_of_scope']}）"
              f"｜誤答 {d['wrong']} 題 {d['wrong_rate']:.1%}，95% 區間 {d['wrong_ci95']}"
              f"｜反問 {d['clarify']} 題 {d['clarify_rate']:.1%}，95% 區間 {d['clarify_ci95']}")
        print(f"   套用「兩組都接近」規則後：{rule[g]}")
    args.out.write_text(json.dumps({
        "model": model,
        "low": chosen["low"],
        "high": chosen["high"],
        "max_wrong_high": args.max_wrong_high,
        "high_risk_subcategories": sorted(HIGH_RISK),
        "dev_questions": len(questions),
        "dev_report": dev,
        "dev_check_with_rule": rule,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已寫入 {args.out}、{args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
