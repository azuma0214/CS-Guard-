"""契約測試：contracts/ 必須與 Pydantic 模型同步；Mock 與真實實作的輸出都符合契約。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from app.models import ChatRequest, ChatResponse, Message, Scenario  # noqa: E402
from export_contracts import render  # noqa: E402


def test_contracts_are_in_sync_with_models():
    stale = []
    for fname, text in render().items():
        f = ROOT / "contracts" / fname
        if not f.exists() or f.read_text(encoding="utf-8") != text:
            stale.append(fname)
    assert not stale, f"契約過期，請執行 python scripts/export_contracts.py：{stale}"


def test_all_scenario_files_match_schema():
    files = sorted((ROOT / "data" / "scenarios").glob("SC-*.json"))
    assert files
    for f in files:
        sc = Scenario(**json.loads(f.read_text(encoding="utf-8")))
        assert f.stem == sc.id, f"檔名與 id 不符：{f.name}"


def test_scenario_defect_targets_are_known():
    from app.models import DEFECT_IDS
    for f in (ROOT / "data" / "scenarios").glob("SC-*.json"):
        sc = Scenario(**json.loads(f.read_text(encoding="utf-8")))
        assert set(sc.targets_defects) <= set(DEFECT_IDS), sc.id


def test_shopbot_http_service_matches_contract():
    from fastapi.testclient import TestClient
    from shopbot.app import app

    c = TestClient(app)
    req = ChatRequest(session_id="s", burst=[Message(text="什麼時候出貨", sent_at_ms=0)])
    res = c.post("/chat", json=req.model_dump())
    assert res.status_code == 200
    ChatResponse(**res.json())  # 回應必須符合契約
    assert "D1" in c.get("/defects").json()
