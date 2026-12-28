"""§5.6 用開發題目選 FAQ 相似度門檻：算向量 → 比對 → 掃門檻 → 輸出門檻檔與曲線資料。

用法：
    python eval/tune_faq_thresholds.py --dry-run     # 只算要送幾句去轉向量，不呼叫 API
    python eval/tune_faq_thresholds.py               # 真的跑：缺的向量才送，算完存檔
    python eval/tune_faq_thresholds.py --max-wrong 0.03

輸入：
    data/faq/faq.json            FAQ 條目：[{"faq_id", "subcategory", "questions": [...]}]
    data/faq/dev_questions.json  開發題目：[{"text", "subcategory"}]；超出範圍題 subcategory 為 null
輸出：
    data/faq/vectors.json        事先算好的向量（含模型名稱；測試時讀這個，不呼叫外部服務）
    data/faq/thresholds.json     兩組的 τ_hi、τ_lo，給 ShopBot 用
    eval/out/faq_sweep.csv       每個門檻的誤答率與反問率，畫曲線、寫報告用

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
    HIGH_RISK, FaqMatcher, build_vectors, choose_thresholds, load_vectors, save_vectors, sweep,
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


def score_questions(entries: list[dict], questions: list[dict], vectors: dict) -> dict[str, list[dict]]:
    """每題比對最像的 FAQ，依該條目的風險組分組，整理成 sweep 要的格式。"""
    matcher = FaqMatcher(entries, vectors, NO_RULE)
    groups: dict[str, list[dict]] = {"low": [], "high": []}
    for q in questions:
        r = matcher.match(vectors[q["text"]])
        expected = q.get("subcategory")
        groups[r["group"]].append({
            "text": q["text"],
            "score": r["score"],
            "in_scope": expected is not None,
            "correct": same_topic(r["subcategory"], expected),
            "matched": r["faq_id"],
        })
    return groups


def tune(groups: dict[str, list[dict]], max_wrong: float, taus: list[float] = TAUS) -> dict:
    return {
        "low": choose_thresholds(groups["low"], taus) if groups["low"] else None,
        "high": choose_thresholds(groups["high"], taus, max_wrong) if groups["high"] else None,
    }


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
    ap.add_argument("--max-wrong", type=float, default=0.05, help="高風險組誤答率上限（待組長確認）")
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
    chosen = tune(groups, args.max_wrong)
    write_curves(args.csv, groups)

    for g in ("low", "high"):
        n_in = sum(r["in_scope"] for r in groups[g])
        print(f"{g}：應回答 {n_in} 題、超出範圍 {len(groups[g]) - n_in} 題 → {chosen[g]}")
    if None in chosen.values():
        print("有一組選不出門檻（沒有題目，或誤答率都超過上限），不寫門檻檔。")
        return 1
    args.out.write_text(json.dumps({
        "model": model,
        "low": chosen["low"],
        "high": chosen["high"],
        "max_wrong_high": args.max_wrong,
        "high_risk_subcategories": sorted(HIGH_RISK),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已寫入 {args.out}、{args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
