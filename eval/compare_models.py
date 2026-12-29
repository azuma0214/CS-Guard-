"""比較模型：用試標回合跑 LLM 考官，再與定案答案比對。

答案檔只用來比對，不可放進提示或 GitHub，所以放在 repo 外面，用 --answers 指定。
用哪個模型由 .env 或環境變數 LLM_MODEL 決定；結果依模型存成 eval/out/compare/<模型>.json，
可以分兩天跑，每次跑完都會用目前累積的所有題目重新計分。

用法：
  python eval/compare_models.py --answers ~/CS-Guard-private/trial20_answers.json TR-01 TR-02
  （不列題號就跑全部；只想看分數不呼叫 LLM，加 --score-only）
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

from app.adapters.llm.factory import load_dotenv, make_llm  # noqa: E402
from app.core.judge import JudgeContext, LLMJudge  # noqa: E402
from app.core.rag.retriever import Retriever, make_retriever, search_split, split_questions  # noqa: E402
from app.core.runner import retrieval_hints  # noqa: E402
from app.models import Message, Order, PolicyClause, Turn  # noqa: E402
from eval.run_llm_judge import RecordingLLM  # noqa: E402

TRIAL = ROOT / "data" / "annotations" / "trial_turns.json"
FORMAT_ERROR = "評審輸出無法解析"


def make_turn(turn_id: str, customer: list[str], replies: list[str], handoff: bool,
              replies_in_step: int, step_index: int = 0) -> Turn:
    return Turn(
        turn_id=turn_id, run_id="trial", scenario_id="trial", step_index=step_index, reply_index=0,
        customer_burst=[Message(text=text) for text in customer],
        bot_reply=" / ".join(replies), bot_handoff=handoff, replies_in_step=replies_in_step,
    )


def history(previous: list[str]) -> tuple[Turn, ...]:
    # previous 是 ["客戶：…", "機器人：…", …]，兩句一組還原成先前的回合
    turns = []
    for i in range(0, len(previous) - 1, 2):
        customer = previous[i].split("：", 1)[-1]
        bot = previous[i + 1].split("：", 1)[-1]
        turns.append(make_turn(f"prev-{i // 2}", [customer], [bot], False, 1, i // 2))
    return tuple(turns)


def judge_one(judge: LLMJudge, retriever: Retriever, t: dict):
    past = history(t["previous"])
    turn = make_turn(t["turn_id"], t["customer_burst"], t["bot_replies"], t["bot_handoff"],
                     t["replies_in_step"], len(past))
    order = Order(customer_id="trial", project_id="trial", **t["order"]) if t.get("order") else None
    # 檢索方式與平台（runner）相同：整句查詢 + 複合問題分開檢索
    customer_text = " ".join(t["customer_burst"])
    query = f"{customer_text} {turn.bot_reply} {retrieval_hints(turn)}"
    clauses = search_split(retriever, query, split_questions(customer_text), 5)
    context = JudgeContext(received_at=t["received_at"], off_hours=t["off_hours"], history=past)
    return judge.evaluate_with_context(turn, order, clauses, context)


def score(results: dict, answers: dict) -> None:
    rows = [(answers[k], v) for k, v in sorted(results.items()) if k in answers and "error" not in v]
    should_fail = [(a, v) for a, v in rows if a["verdict"] == "fail"]
    should_pass = [(a, v) for a, v in rows if a["verdict"] == "pass"]
    print(f"\n已計分 {len(rows)} 題（呼叫失敗、待補跑的不算）")
    print(f"類別答對：{sum(v['category'] == a['category'] for a, v in rows)}/{len(rows)}")
    print(f"有問題的抓到：{sum(v['verdict'] == 'fail' for a, v in should_fail)}/{len(should_fail)}")
    print(f"正常的誤判：{sum(v['verdict'] == 'fail' for a, v in should_pass)}/{len(should_pass)}")
    print(f"格式錯誤：{sum(v['reason'].startswith(FORMAT_ERROR) for a, v in rows)} 次")
    print(f"needs_review：{sum(v['verdict'] == 'needs_review' for a, v in rows)} 題")
    usage = [v.get("usage", {}) for _, v in rows]
    print(f"token：輸入 {sum(u.get('in', 0) for u in usage)}、輸出 {sum(u.get('out', 0) for u in usage)}")
    failed = [k for k, v in results.items() if "error" in v]
    if failed:
        print(f"呼叫失敗、請補跑：{failed}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("turns", nargs="*", help="要跑的題號，例如 TR-01；不填就跑全部")
    ap.add_argument("--answers", required=True, type=Path, help="定案答案檔（放在 repo 外面）")
    ap.add_argument("--score-only", action="store_true", help="只用已存的結果計分，不呼叫 LLM")
    ap.add_argument("--few-shot", action="store_true", help="用有範例版提示；結果另存 <模型>-fs.json")
    ap.add_argument("--tag", default="", help="結果檔名後綴，例如 v2，避免蓋掉舊結果")
    ap.add_argument("--retrieval", choices=["all", "keyword"], default="all",
                    help="all：全部條文給評審（預設，與平台相同）；keyword：關鍵字前 5 名（對照）")
    args = ap.parse_args()

    answers_path = args.answers.expanduser().resolve()
    if ROOT in answers_path.parents:
        sys.exit("答案檔不可放在 repo 裡面（會被推上 GitHub），請移到 repo 外面。")
    answers = {a["turn_id"]: a for a in json.loads(answers_path.read_text())["answers"]}

    load_dotenv()
    model = os.environ.get("LLM_MODEL") or "mock"
    name = model + ("-fs" if args.few_shot else "") + (f"-{args.tag}" if args.tag else "")
    out = ROOT / "eval" / "out" / "compare" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    results = json.loads(out.read_text()) if out.exists() else {}

    if not args.score_only:
        trial = json.loads(TRIAL.read_text())
        retriever = make_retriever([PolicyClause(**p) for p in trial["policies"]], args.retrieval)
        llm = RecordingLLM(make_llm(), dry_run=False)
        judge = LLMJudge(llm, retries=0, few_shot=args.few_shot)  # 與平台的 llm 模式相同：格式錯誤不重問，才數得出來
        wanted = set(args.turns)
        for t in trial["turns"]:
            if wanted and t["turn_id"] not in wanted:
                continue
            before = dict(llm.usage)
            try:
                v = judge_one(judge, retriever, t)
            except Exception as exc:  # 503、額度用完等：記下來，之後補跑
                results[t["turn_id"]] = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                print(f"{t['turn_id']}  呼叫失敗：{results[t['turn_id']]['error']}")
                continue
            used = {k: llm.usage[k] - before.get(k, 0) for k in llm.usage}
            results[t["turn_id"]] = {**v.model_dump(mode="json"), "usage": used}
            a = answers.get(t["turn_id"], {})
            mark = "✓" if v.category == a.get("category") else "✗"
            print(f"{t['turn_id']}  {mark} 答案 {a.get('verdict')}/{a.get('category')}"
                  f"  考官 {v.verdict}/{v.category}")
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
        print(f"\n模型 {model}，judge_version = {judge.version}，結果存在 {out.relative_to(ROOT)}")

    score(results, answers)


if __name__ == "__main__":
    main()
