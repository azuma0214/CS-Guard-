"""正式評估：用考官評判已標註的對話，只存判定，不需要、也不讀取答案檔。

執行的人（C）不可看到標準答案（規格 §15.2），所以計分由 F 另外做。
對話檔含評估題，結果的理由可能引用題目，兩者都不可放進 GitHub；程式會拒絕 repo 內的路徑。
每個回合用標註時存下的機器人回覆，不重新產生。快取一律不用。

用法：
  python eval/run_formal.py --turns ~/CS-Guard-private/formal_turns.json --dry-run   # 只檢查，不花錢
  python eval/run_formal.py --turns ~/CS-Guard-private/formal_turns.json             # 無範例版
  python eval/run_formal.py --turns ~/CS-Guard-private/formal_turns.json --few-shot  # 有範例版
中斷後再執行同一指令會接著跑，已完成的回合不重跑。結果存在對話檔旁邊。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.adapters.llm.factory import load_dotenv, make_llm  # noqa: E402
from app.config import load_policies  # noqa: E402
from app.core.judge import JudgeContext, LLMJudge  # noqa: E402
from app.models import Order, Turn  # noqa: E402
from eval.compare_models import make_turn  # noqa: E402

FORBIDDEN = {"answer", "category", "verdict", "labels", "defects", "expected", "emotion"}


def load_turns(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for t in data["turns"]:
        leaked = FORBIDDEN & set(t)
        if leaked:
            raise ValueError(f"{t['turn_id']} 含有答案或缺陷欄位：{sorted(leaked)}")
    ids = [t["turn_id"] for t in data["turns"]]
    if len(ids) != len(set(ids)):
        raise ValueError("題號重複")
    return data


def build_input(t: dict) -> tuple[Turn, Order | None, JudgeContext]:
    """先前回合帶入當時實際有沒有轉真人，考官才能判斷「已轉過」。"""
    past = tuple(
        make_turn(f"prev-{i}", p["customer_burst"], p["bot_replies"], p["bot_handoff"], len(p["bot_replies"]), i)
        for i, p in enumerate(t["previous"])
    )
    turn = make_turn(t["turn_id"], t["customer_burst"], t["bot_replies"], t["bot_handoff"],
                     len(t["bot_replies"]), len(past))
    order = Order(customer_id="formal", project_id="formal", **t["order"]) if t.get("order") else None
    return turn, order, JudgeContext(received_at=t["received_at"], off_hours=t["off_hours"], history=past)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--turns", required=True, type=Path, help="對話檔（放在 repo 外面）")
    ap.add_argument("--few-shot", action="store_true", help="用有範例版提示")
    ap.add_argument("--dry-run", action="store_true", help="只檢查檔案與提示，不呼叫模型")
    args = ap.parse_args()

    path = args.turns.expanduser().resolve()
    if ROOT in path.parents:
        sys.exit("對話檔不可放在 repo 裡面（會被推上 GitHub），請移到 repo 外面。")
    raw = path.read_bytes()
    data = load_turns(path)
    clauses = [c.model_dump() for c in load_policies()]
    digest = hashlib.sha256(raw).hexdigest()[:12]

    if args.dry_run:
        judge = LLMJudge(None, retries=0, few_shot=args.few_shot)
        for t in data["turns"]:
            turn, order, context = build_input(t)
            judge.build_messages(turn, order, clauses, context=context)
        print(f"檢查通過：{len(data['turns'])} 回合、{len(clauses)} 條條文、對話檔 {digest}、{judge.version}")
        return

    load_dotenv()
    llm = make_llm()
    model = os.environ.get("LLM_MODEL") or "mock"
    judge = LLMJudge(llm, retries=0, few_shot=args.few_shot)
    meta = {"model": model, "judge_version": judge.version, "turns_sha256": digest, "clauses": len(clauses)}
    out = path.with_name(f"formal_results{'_fs' if args.few_shot else ''}.json")
    saved = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"meta": meta, "results": {}}
    if saved["meta"] != meta:
        sys.exit(f"{out.name} 是用不同的模型、提示或對話檔跑的，請先改名另存，不要混在一起。\n"
                 f"舊：{saved['meta']}\n新：{meta}")
    print(f"模型 {model}，{judge.version}，對話檔 {digest}")

    def save() -> None:
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(out)

    for n, t in enumerate(data["turns"], 1):
        if t["turn_id"] in saved["results"]:
            continue
        turn, order, context = build_input(t)
        try:
            v = judge.evaluate_with_context(turn, order, clauses, context)
        except Exception as exc:  # 503、額度用完等：已完成的都存好了，再執行同一指令補跑
            sys.exit(f"{t['turn_id']} 呼叫失敗：{type(exc).__name__}；"
                     f"已完成 {len(saved['results'])} 回合，稍後再執行同一指令。")
        saved["results"][t["turn_id"]] = {
            **v.model_dump(mode="json"), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        save()
        print(f"{n}/{len(data['turns'])}  {t['turn_id']}  完成")
    print(f"\n全部完成：{len(saved['results'])}/{len(data['turns'])} 回合，結果在 {out}\n請把這個檔案傳給 F 計分，不要放進 GitHub。")


if __name__ == "__main__":
    main()
