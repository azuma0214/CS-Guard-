"""用真的 LLM 評審跑指定情境，印出每個回合的判定。第一次接 Gemini 時用來「先跑通一題」。

用法：
    python eval/run_llm_judge.py --dry-run                 # 只印出要送給評審的提示，不呼叫 LLM、不花額度
    python eval/run_llm_judge.py                           # 跑 SC-001（基準版）
    python eval/run_llm_judge.py SC-001 SC-002 --defects D1

設定讀自專案根目錄的 .env（LLM_PROVIDER、LLM_API_KEY、LLM_MODEL、LLM_DAILY_CALL_LIMIT）。
注意：只用我們自己編的情境；別人給的真實客服對話不要送進免費方案（免費方案的資料會被供應商使用）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.adapters.agent.inprocess import InProcessAgentAdapter  # noqa: E402
from app.adapters.llm.factory import USAGE_FILE, load_dotenv, make_llm  # noqa: E402
from app.adapters.storage.memory import MemoryStorageAdapter  # noqa: E402
from app.config import load_orders, load_policies, load_scenarios  # noqa: E402
from app.core.judge import JudgeContext, LLMJudge  # noqa: E402
from app.core.rag.retriever import make_retriever  # noqa: E402
from app.core.runner import Runner  # noqa: E402
from app.models import RunConfig  # noqa: E402
from shopbot.engine import ShopBot  # noqa: E402


class RecordingLLM:
    """包住 LLMAdapter：累計 token 用量；dry-run 時只記下提示、不送出。"""

    def __init__(self, inner, dry_run: bool):
        self.inner, self.dry_run = inner, dry_run
        self.calls = 0
        self.usage = {"in": 0, "out": 0}
        self.prompts: list[list[dict]] = []

    def complete(self, messages, **kw):
        self.prompts.append(messages)
        if self.dry_run:
            return {"text": "", "parsed": None, "usage": {"in": 0, "out": 0}, "model": "dry-run"}
        res = self.inner.complete(messages, **kw)
        self.calls += 1
        for k in ("in", "out"):
            self.usage[k] += res["usage"].get(k, 0)
        return res

    def embed(self, texts):
        return self.inner.embed(texts)


class ErrorCapturingJudge:
    """Runner 會把例外吞掉、只記錯誤代碼；這裡先記下訊息，方便除錯。"""

    def __init__(self, judge: LLMJudge):
        self.judge, self.errors = judge, []

    def evaluate_with_context(self, turn, order, clauses, context: JudgeContext):
        try:
            return self.judge.evaluate_with_context(turn, order, clauses, context)
        except Exception as e:
            self.errors.append(f"{turn.turn_id}: {type(e).__name__}: {e}")
            raise


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", default=["SC-001"])
    ap.add_argument("--defects", nargs="*", default=[])
    ap.add_argument("--dry-run", action="store_true", help="只印提示，不呼叫 LLM")
    ap.add_argument("--few-shot", action="store_true", help="用有範例版提示（data/judge/few_shot.json）")
    ap.add_argument("--retrieval", choices=["all", "keyword"], default=None,
                    help="all：全部條文（預設）；keyword：關鍵字前 5 名（對照）")
    args = ap.parse_args()

    load_dotenv()
    orders, policies, scenarios = load_orders(), load_policies(), load_scenarios()
    unknown = [s for s in args.scenarios if s not in scenarios]
    if unknown:
        sys.exit(f"未知情境：{unknown}")

    llm = RecordingLLM(None if args.dry_run else make_llm(), args.dry_run)
    judge = ErrorCapturingJudge(LLMJudge(llm, few_shot=args.few_shot))
    runner = Runner(
        agent=InProcessAgentAdapter(ShopBot(orders)),
        judge=judge,
        retriever=make_retriever(policies, args.retrieval),
        storage=MemoryStorageAdapter(orders, policies),
        scenarios=scenarios,
    )
    result = runner.run(RunConfig(scenario_ids=args.scenarios, defects=args.defects))

    if args.dry_run:
        if llm.prompts:
            system, user = llm.prompts[0][0]["content"], llm.prompts[0][1]["content"]
            print("=== system（評分準則 + 規格 §5.2–§5.5、§5.10、§6）===")
            print(system)
            print("\n=== user（第一個回合的證據；不含情境的 expected）===")
            print(json.dumps(json.loads(user), ensure_ascii=False, indent=2))
            print(f"\nsystem 約 {len(system)} 字、user 約 {len(user)} 字（只顯示第一個回合）")
        print(f"judge_version = {judge.judge.version}")
        return

    verdicts = {v.turn_id: v for v in result.verdicts}
    for t in result.turns:
        v = verdicts.get(t.turn_id)
        customer = " / ".join(m.text or f"[{m.marker}]" for m in t.customer_burst)
        print(f"\n--- {t.turn_id}")
        print(f"客戶：{customer}")
        print(f"機器人：{t.bot_reply}（轉真人={t.bot_handoff}）")
        if v is None:
            # Runner 會把評審出錯的回合記在 errors、不產生判定；不要因此中斷其餘回合
            print("判定：error  （評審出錯，原因見最後的錯誤訊息）")
            continue
        print(f"判定：{v.verdict}  類別：{v.category}  次要：{v.secondary}  信心：{v.confidence}")
        print(f"理由：{v.reason}")
        print(f"引用：{[c.ref for c in v.citations]}  引用有效：{v.citation_valid}")
    for e in judge.errors:
        print(f"\n[錯誤] {e}")
    if result.summary.get("errors"):
        print(f"\n失敗的情境：{result.summary['errors']}")
    print(f"\njudge_version = {judge.judge.version}")
    print(f"本次呼叫 {llm.calls} 次，token：輸入 {llm.usage['in']}、輸出 {llm.usage['out']}")
    if USAGE_FILE.exists():
        print(f"今天累計呼叫（{USAGE_FILE.name}）：{USAGE_FILE.read_text()}")


if __name__ == "__main__":
    main()
