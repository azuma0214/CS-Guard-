"""缺陷注入實驗：基準版 + 每個缺陷各跑一次，輸出偵測率與誤報率。

用法：python eval/run_injection.py [--judge rule]
目前只有規則式評審（基準線）。**這個結果不能當成系統的成效**，因為規則式評審會讀情境的 expected；
它的用途是驗證流程與 ShopBot 的缺陷行為。LLM 評審接上後，用同一支腳本重跑才有意義。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.adapters.agent.inprocess import InProcessAgentAdapter  # noqa: E402
from app.adapters.storage.memory import MemoryStorageAdapter  # noqa: E402
from app.config import load_orders, load_policies, load_scenarios  # noqa: E402
from app.core.judge import RuleJudge  # noqa: E402
from app.core.rag.retriever import KeywordRetriever  # noqa: E402
from app.core.runner import Runner  # noqa: E402
from app.models import DEFECT_IDS, RunConfig  # noqa: E402
from eval.metrics import detection_rate, false_positive_rate  # noqa: E402
from shopbot.engine import ShopBot  # noqa: E402


def build_runner() -> tuple[Runner, dict]:
    orders, policies, scenarios = load_orders(), load_policies(), load_scenarios()
    runner = Runner(
        agent=InProcessAgentAdapter(ShopBot(orders)),
        judge=RuleJudge(scenarios),
        retriever=KeywordRetriever(policies),
        storage=MemoryStorageAdapter(orders, policies),
        scenarios=scenarios,
    )
    return runner, scenarios


def main() -> None:
    runner, scenarios = build_runner()
    base = runner.run(RunConfig(defects=[]))
    out = {"baseline": {"summary": base.summary, "false_positive": false_positive_rate(base)}, "defects": []}
    for d in DEFECT_IDS:
        r = runner.run(RunConfig(defects=[d]))
        out["defects"].append(detection_rate(r, scenarios, d))
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
