"""REST API 骨架（WP1 維護）。

目前：記憶體儲存、同步執行（Mock 下很快）、規則式評審。
之後：換 PostgreSQL 版 StorageAdapter、非同步執行、LLM 評審——路由與回應格式不變。
環境變數 AGENT_BASE_URL 有值時，改用 HTTP 呼叫獨立部署的 ShopBot-Mock。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

from ..adapters.agent.http import HttpAgentAdapter
from ..adapters.agent.inprocess import InProcessAgentAdapter
from ..adapters.storage.memory import MemoryStorageAdapter
from ..config import ROOT, load_orders, load_policies, load_scenarios
from ..core.judge import RuleJudge
from ..core.rag.retriever import KeywordRetriever
from ..core.runner import Runner
from ..models import Annotation, RunConfig, RunResult, Scenario, Turn, Verdict

sys.path.insert(0, str(ROOT))
from eval.metrics import calibration  # noqa: E402
from shopbot.engine import ShopBot  # noqa: E402


def create_app() -> FastAPI:
    orders, policies, scenarios = load_orders(), load_policies(), load_scenarios()
    storage = MemoryStorageAdapter(orders, policies)
    base_url = os.environ.get("AGENT_BASE_URL")
    agent = HttpAgentAdapter(base_url) if base_url else InProcessAgentAdapter(ShopBot(orders))
    runner = Runner(agent, RuleJudge(scenarios), KeywordRetriever(policies), storage, scenarios)

    app = FastAPI(title="CS-Guard API", version="0.1.0")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/scenarios", response_model=list[Scenario])
    def list_scenarios(tag: str | None = Query(None)) -> list[Scenario]:
        items = list(scenarios.values())
        return [s for s in items if tag in s.tags] if tag else items

    @app.get("/scenarios/{scenario_id}", response_model=Scenario)
    def get_scenario(scenario_id: str) -> Scenario:
        if scenario_id not in scenarios:
            raise HTTPException(404, {"code": "not_found", "message": f"沒有情境 {scenario_id}"})
        return scenarios[scenario_id]

    @app.post("/runs", response_model=RunResult)
    def create_run(config: RunConfig) -> RunResult:
        unknown = [s for s in (config.scenario_ids or []) if s not in scenarios]
        if unknown:
            raise HTTPException(422, {"code": "unknown_scenario", "message": f"未知情境：{unknown}"})
        return runner.run(config)

    @app.get("/runs/{run_id}", response_model=RunResult)
    def get_run(run_id: str) -> RunResult:
        run = storage.get_run(run_id)
        if not run:
            raise HTTPException(404, {"code": "not_found", "message": f"沒有執行 {run_id}"})
        return run

    @app.get("/runs/{run_id}/turns", response_model=list[Turn])
    def run_turns(run_id: str) -> list[Turn]:
        return storage.list_turns(run_id)

    @app.get("/runs/{run_id}/verdicts", response_model=list[Verdict])
    def run_verdicts(run_id: str) -> list[Verdict]:
        return storage.list_verdicts(run_id)

    @app.post("/annotations")
    def add_annotation(ann: Annotation) -> dict:
        storage.save_annotation(ann)
        return {"ok": True}

    @app.get("/runs/{run_id}/calibration")
    def run_calibration(run_id: str) -> dict:
        if not storage.get_run(run_id):
            raise HTTPException(404, {"code": "not_found", "message": f"沒有執行 {run_id}"})
        return calibration(storage.list_verdicts(run_id), storage.list_annotations(run_id))

    return app


app = create_app()
