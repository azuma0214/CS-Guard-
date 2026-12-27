"""Run offline WP1 acceptance and publish only timings and pass/fail metadata."""
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "test_mock_batch_20x3": "Mock 批次 20 題 × 3 回合",
    "test_author_to_export": "編題、執行、盲標、裁決、匯出與重啟",
    "test_blind_isolation": "盲標分頁、權限與資料隔離",
    "test_worker_process_recovery": "程序中斷、排隊復原與重新接單",
}


class Results:
    def __init__(self):
        self.batch_seconds = None
        self.cases = {name: {"label": label, "status": "NOT_RUN", "seconds": 0.0}
                      for name, label in CASES.items()}

    def pytest_runtest_logreport(self, report):
        case = self.cases.get(report.nodeid.split("::")[-1])
        if case is None:
            return
        case["seconds"] += report.duration
        if report.failed:
            case["status"] = "FAIL"
        elif case["status"] != "FAIL" and (report.skipped or report.when == "call"):
            case["status"] = "SKIP" if report.skipped else "PASS"
        for key, value in report.user_properties:
            if key == "batch_seconds":
                self.batch_seconds = value


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "platform-acceptance")
    folder = parser.parse_args().output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    # app.api.main also builds a default app during import, before fixtures run.
    os.environ.update(DATABASE_URL="memory", CSGUARD_JUDGE_MODE="rule", AGENT_BASE_URL="",
                      CSGUARD_ROOT=str(ROOT), CSGUARD_API_KEY="")
    for key in ("PYTEST_ADDOPTS", "CSGUARD_MAX_SCENARIOS", "CSGUARD_WRITES_PER_MINUTE",
                "CSGUARD_RUNS_PER_DAY", "CSGUARD_QUEUE_CAPACITY", "LLM_API_KEY"):
        os.environ.pop(key, None)
    result = Results()
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="csguard-platform-") as tmp:
        code = pytest.main([
            "-q", "-p", "no:cacheprovider", "--tb=short",
            "--basetemp", str(Path(tmp) / "pytest"),
            str(ROOT / "tests/test_platform_acceptance.py"),
        ], plugins=[result])
    elapsed = round(time.perf_counter() - start, 4)
    passed = code == 0 and result.batch_seconds is not None and all(
        case["status"] == "PASS" for case in result.cases.values()
    )
    for case in result.cases.values():
        case["seconds"] = round(case["seconds"], 4)
    summary = {
        "status": "PASS" if passed else "FAIL", "revision": revision(),
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(), "os": platform.system(), "seconds": elapsed,
        "batch_seconds": result.batch_seconds, "budget_seconds": 60, "cases": result.cases,
    }
    timing = "無可用數據" if result.batch_seconds is None else f"{result.batch_seconds:.4f} 秒"
    lines = [
        f"# CS-Guard 平台驗收 · {summary['status']}", "",
        f"基準提交 {summary['revision']} ｜ {summary['utc']} ｜ {summary['os']} · Python {summary['python']}", "",
        f"Mock 批次耗時 **{timing}**，門檻 60 秒。整套平台驗收耗時 {elapsed} 秒。", "",
        "| 項目 | 結果 | 測試耗時（秒） |", "|---|---|---:|",
        *[f"| {x['label']} | {x['status']} | {x['seconds']:.4f} |" for x in result.cases.values()],
        "", "批次計時從送出背景任務到取得報告，含 SQLite 寫入與狀態輪詢，不含建立測試題。",
        "使用 FastAPI TestClient、程序內 ShopBot 和離線考官。未涵蓋瀏覽器、代理、Docker 或付費模型。", "",
    ]
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    (folder / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{summary['status']} | batch={result.batch_seconds}s | reports={folder}")
    return int(code) or int(not passed)


if __name__ == "__main__":
    sys.exit(main())
