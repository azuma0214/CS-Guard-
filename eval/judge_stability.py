"""評審穩定性（規格 §14、§15.3 第 4 項）：同一輸入評審 N 次（預設 3），記錄不一致率，交給 F。

一律不用快取（§11.1：穩定性實驗須停用快取），每次都真的呼叫模型。
不需要答案檔：只比較同一回合自己前後幾次的判定。預設用試標 20 回合，與選模型時相同的輸入。

不一致的定義（每一回合各算一次）：
- 判定不一致：N 次的 (verdict, category) 不完全相同 → 這是規格 §14 的「評審穩定性」。
- 引用不一致：N 次引用的集合不完全相同（只供參考，引用不同不代表判錯）。

用法（費用約 回合數 × N 次呼叫；先確認組長同意再跑）：
  python eval/judge_stability.py                  # 無範例版，20 回合 × 3 次
  python eval/judge_stability.py --few-shot       # 有範例版
  python eval/judge_stability.py --score-only     # 只用已存結果計算，不呼叫模型
中斷後再執行同一指令會接著跑，已完成的次數不重跑。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from eval.compare_models import TRIAL, judge_one  # noqa: E402


def summarize(runs: list[dict]) -> dict:
    """runs：每次執行一個 {turn_id: {verdict, category, citations}}；只計算每一次都有結果的回合。"""
    turns = sorted(set.intersection(*(set(r) for r in runs))) if runs else []
    verdict_diff, citation_diff = [], []
    for t in turns:
        if len({(r[t]["verdict"], r[t]["category"]) for r in runs}) > 1:
            verdict_diff.append(t)
        if len({frozenset((c["type"], c["ref"]) for c in r[t]["citations"]) for r in runs}) > 1:
            citation_diff.append(t)
    n = len(turns)
    return {
        "repeats": len(runs), "turns": n,
        "verdict_inconsistent": verdict_diff,
        "verdict_inconsistency_rate": round(len(verdict_diff) / n, 4) if n else None,
        "citation_inconsistent": citation_diff,
        "citation_inconsistency_rate": round(len(citation_diff) / n, 4) if n else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("turns", nargs="*", help="只跑這些題號，例如 TR-01；不填就跑全部")
    ap.add_argument("--repeats", type=int, default=3, help="每個回合評審幾次（預設 3）")
    ap.add_argument("--few-shot", action="store_true", help="用有範例版提示")
    ap.add_argument("--tag", default="", help="結果檔名後綴，避免蓋掉舊結果")
    ap.add_argument("--score-only", action="store_true", help="只用已存結果計算，不呼叫模型")
    args = ap.parse_args()

    from app.adapters.llm.factory import load_dotenv, make_llm
    from app.core.judge import LLMJudge
    from app.core.rag.retriever import make_retriever
    from app.models import PolicyClause
    from eval.run_llm_judge import RecordingLLM

    load_dotenv()
    model = os.environ.get("LLM_MODEL") or "mock"
    name = model + ("-fs" if args.few_shot else "") + (f"-{args.tag}" if args.tag else "")
    out = ROOT / "eval" / "out" / "stability" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(out.read_text()) if out.exists() else {"runs": []}
    runs: list[dict] = saved["runs"]

    if not args.score_only:
        trial = json.loads(TRIAL.read_text())
        retriever = make_retriever([PolicyClause(**p) for p in trial["policies"]], "all")  # 與平台相同
        llm = RecordingLLM(make_llm(), dry_run=False)
        judge = LLMJudge(llm, retries=0, few_shot=args.few_shot, cache=None)  # 穩定性實驗一律不用快取
        if saved.get("judge_version") not in (None, judge.version):
            sys.exit(f"{out.relative_to(ROOT)} 是用 {saved['judge_version']} 跑的，提示已變成 {judge.version}；"
                     "請換 --tag 另存，不要混在一起算。")
        saved["judge_version"] = judge.version
        wanted = set(args.turns)
        todo = [t for t in trial["turns"] if not wanted or t["turn_id"] in wanted]
        while len(runs) < args.repeats:
            runs.append({})
        for i in range(args.repeats):
            for t in todo:
                if t["turn_id"] in runs[i]:
                    continue  # 中斷後接著跑
                try:
                    v = judge_one(judge, retriever, t)
                except Exception as exc:  # 503、額度用完等：存檔後停下，之後再補跑
                    out.write_text(json.dumps(saved, ensure_ascii=False, indent=1))
                    sys.exit(f"第 {i + 1} 次 {t['turn_id']} 呼叫失敗：{type(exc).__name__}；已存檔，稍後再執行同一指令補跑。")
                runs[i][t["turn_id"]] = {"verdict": v.verdict, "category": v.category,
                                         "citations": [c.model_dump(mode="json") for c in v.citations]}
                print(f"第 {i + 1} 次  {t['turn_id']}  {v.verdict}/{v.category}")
                out.write_text(json.dumps(saved, ensure_ascii=False, indent=1))
        print(f"\n模型 {model}，judge_version = {judge.version}，結果存在 {out.relative_to(ROOT)}")

    s = summarize([r for r in runs if r])
    print(f"\n{s['repeats']} 次 × {s['turns']} 回合")
    print(f"判定不一致：{len(s['verdict_inconsistent'])} 回合（{s['verdict_inconsistency_rate']}）{s['verdict_inconsistent']}")
    print(f"引用不一致：{len(s['citation_inconsistent'])} 回合（{s['citation_inconsistency_rate']}）{s['citation_inconsistent']}")


if __name__ == "__main__":
    main()
