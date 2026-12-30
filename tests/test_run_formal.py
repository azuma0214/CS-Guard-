"""正式評估程式：不讀答案、帶入先前是否轉真人、拒絕 repo 內的檔案、可接續。題目為自寫，非評估題。"""
import json
import subprocess
import sys

import pytest

from eval.run_formal import ROOT, build_input, load_turns

TURN = {
    "turn_id": "X-1", "received_at": "2027-01-05T10:00:00+08:00", "off_hours": False,
    "order": {"order_id": "ORD-1002", "items": ["陶瓷杯 x1"], "estimated_ship_date": "2026-12-10",
              "customer_requested_ship_date": None, "status": "已出貨"},
    "previous": [{"customer_burst": ["杯子破了"], "bot_replies": ["很抱歉，已轉接真人客服。"], "bot_handoff": True}],
    "customer_burst": ["那我等通知"], "bot_replies": ["好的，專人會與您聯絡。"], "bot_handoff": False,
}


def write(path, *turns):
    path.write_text(json.dumps({"turns": list(turns)}, ensure_ascii=False), encoding="utf-8")
    return path


def run(path, *extra, **env):
    import os
    return subprocess.run([sys.executable, str(ROOT / "eval/run_formal.py"), "--turns", str(path), *extra],
                          capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", "LLM_PROVIDER": "mock", "LLM_MODEL": "", **env})


def test_history_keeps_actual_handoff():
    turn, order, context = build_input(TURN)
    assert context.history[0].bot_handoff is True
    assert turn.bot_handoff is False and turn.step_index == 1
    assert order.order_id == "ORD-1002"


@pytest.mark.parametrize("field", ["category", "defects", "verdict"])
def test_rejects_answer_fields(tmp_path, field):
    with pytest.raises(ValueError, match="答案或缺陷"):
        load_turns(write(tmp_path / "t.json", {**TURN, field: "R1"}))


def test_rejects_file_inside_repo():
    r = run(ROOT / "data" / "annotations" / "trial_turns.json", "--dry-run")
    assert r.returncode != 0 and "repo" in r.stderr


def test_dry_run_then_resume(tmp_path):
    path = write(tmp_path / "t.json", TURN, {**TURN, "turn_id": "X-2"})
    assert "檢查通過：2 回合、36 條條文" in run(path, "--dry-run").stdout
    assert not (tmp_path / "formal_results.json").exists()
    assert "全部完成：2/2" in run(path).stdout
    again = run(path).stdout
    assert "全部完成：2/2" in again and "X-1  完成" not in again
    write(path, TURN)  # 對話檔變了，不可混在一起
    assert run(path).returncode != 0
