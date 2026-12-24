"""把 Pydantic 模型輸出成 contracts/*.schema.json 與 openapi.json。

契約的唯一來源是 backend/app/models/schemas.py。改動模型後執行本腳本，並把輸出一起提交。
CI 會檢查 contracts/ 是否與模型同步（tests/test_contracts.py）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.models import (  # noqa: E402
    Annotation, ChatRequest, ChatResponse, Order, PolicyClause, RunReport, Scenario, ScenarioWrite, Turn, Verdict,
)

SCHEMAS = {
    "run-report": RunReport,
    "scenario": Scenario,
    "scenario-write": ScenarioWrite,
    "turn": Turn,
    "verdict": Verdict,
    "annotation": Annotation,
    "order": Order,
    "policy-clause": PolicyClause,
    "shopbot-chat-request": ChatRequest,
    "shopbot-chat-response": ChatResponse,
}


def render() -> dict[str, str]:
    out = {
        f"{name}.schema.json": json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        for name, model in SCHEMAS.items()
    }
    from app.api.main import create_app

    out["openapi.json"] = json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return out


def main() -> None:
    target = ROOT / "contracts"
    target.mkdir(exist_ok=True)
    for fname, text in render().items():
        (target / fname).write_text(text, encoding="utf-8")
    print(f"已輸出 {len(SCHEMAS) + 1} 個契約檔到 {target}")


if __name__ == "__main__":
    main()
