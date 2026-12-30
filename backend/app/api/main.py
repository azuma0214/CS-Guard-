"""REST API 骨架（WP1 維護）。

使用 DATABASE_URL 選擇 SQLite 或記憶體儲存，支援同步與背景執行。
環境變數 AGENT_BASE_URL 有值時，改用 HTTP 呼叫獨立部署的 ShopBot-Mock。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Response

from .guard import WriteGuard, positive_limit
from .jobs import RunQueue
from .line_review import line_routes
from .scenarios import ScenarioCatalog, scenario_routes
from ..adapters.llm.factory import make_llm
from ..adapters.llm.gemini import LLMError
from ..adapters.llm.mock import MockLLMAdapter
from ..adapters.agent.http import HttpAgentAdapter
from ..adapters.agent.inprocess import InProcessAgentAdapter
from ..adapters.storage.memory import MemoryStorageAdapter
from ..adapters.storage.sqlite import SQLiteStorageAdapter
from ..config import ROOT, load_orders, load_policies, load_scenarios
from ..core.judge import LLMJudge, RuleJudge, few_shot_enabled
from ..core.judge_cache import make_judge_cache
from ..core.rag.retriever import make_retriever
from ..core.reporter import build_report
from ..core.runner import Runner
from ..models import BlindAnnotation, BlindContext, BlindPage, BlindTurn
from ..models import AnnotationPage, RunPage, RunStatus, TurnDetail
from ..models import Annotation, RunConfig, RunReport, RunResult, Turn, Verdict

sys.path.insert(0, str(ROOT))
from eval.evaluation import Evaluation, evaluate_run  # noqa: E402
from eval.export_csv import export_csv  # noqa: E402
from eval.metrics import calibration  # noqa: E402
from shopbot.engine import ShopBot  # noqa: E402
from shopbot.faq_runtime import build_faq_runtime  # noqa: E402


def create_app() -> FastAPI:
    mode = os.getenv("CSGUARD_JUDGE_MODE", "rule").strip().lower()
    if mode not in {"rule", "mock", "llm"}:
        raise ValueError("CSGUARD_JUDGE_MODE must be rule, mock or llm")
    llm_judge = None
    adapter = None
    if mode == "llm":
        try:
            adapter = make_llm()
        except (LLMError, ValueError):
            # Keep read-only endpoints available without exposing provider configuration.
            pass
        else:
            # CSGUARD_JUDGE_CACHE=1 才開相同輸入快取（§11.1）；預設每次都真的呼叫
            llm_judge = LLMJudge(adapter, retries=0, few_shot=few_shot_enabled(), cache=make_judge_cache())
            if isinstance(adapter, MockLLMAdapter):
                llm_judge.version = "mock-llm-v1"
    orders, policies, seeds = load_orders(), load_policies(), load_scenarios()
    url = os.environ.get("DATABASE_URL", "").strip()
    db_path = None
    if not url or url == "memory":
        storage = MemoryStorageAdapter(orders, policies)
    elif url.startswith("sqlite:///") and url not in ("sqlite:///", "sqlite:///:memory:"):
        path = Path(url.removeprefix("sqlite:///"))
        db_path = ROOT / path
        storage = SQLiteStorageAdapter(orders, policies, db_path)
    else:
        raise ValueError("DATABASE_URL 必須是 memory 或 sqlite:///檔案路徑")
    guard = WriteGuard(db_path)
    protected = [Depends(guard.authorize)]
    errors = {
        401: {"description": "Missing or invalid X-API-Key"},
        429: {"description": "Usage limit reached. Check Retry-After."},
        503: {"description": "Server key not configured. Read only."},
    }
    base_url = os.environ.get("AGENT_BASE_URL")
    if base_url:
        agent = HttpAgentAdapter(base_url, timeout_s=positive_limit("CSGUARD_AGENT_TIMEOUT_SECONDS", 30))
    else:
        faq_matcher, faq_embed = build_faq_runtime()
        agent = InProcessAgentAdapter(ShopBot(orders, faq_matcher=faq_matcher, embed=faq_embed))
    catalog = ScenarioCatalog(seeds, storage, guard)
    retriever = make_retriever(policies)  # CSGUARD_RETRIEVAL：all（預設）或 keyword

    jobs = RunQueue(storage, positive_limit("CSGUARD_QUEUE_CAPACITY", 8))
    app = FastAPI(title="CS-Guard API", version="0.1.0", lifespan=jobs.lifespan)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(line_routes(guard))
    app.include_router(scenario_routes(catalog, errors))

    internal = {
        401: errors[401],
        503: {"description": "Service key not configured"},
    }
    missing = {**internal, 404: {"description": "Run or turn not found"}}

    @app.get("/runs", dependencies=protected, responses=internal)
    def list_runs(response: Response, status: RunStatus | None = None,
                  offset: int = Query(0, ge=0, le=2147483647),
                  limit: int = Query(20, ge=1, le=100)) -> RunPage:
        """內部批次清單，按建立順序由新到舊，created_at 使用 UTC。"""
        response.headers["Cache-Control"] = "no-store"
        return storage.list_runs(status, offset, limit)

    @app.get("/runs/{run_id}/annotations", dependencies=protected, responses=missing)
    def run_annotations(run_id: str, response: Response, offset: int = Query(0, ge=0, le=2147483647),
                        limit: int = Query(20, ge=1, le=100)) -> AnnotationPage:
        """內部覆核用。依首次標註順序回傳，修正同一人的標註不增加筆數。"""
        response.headers["Cache-Control"] = "no-store"
        page = storage.annotation_page(run_id, offset, limit)
        if page is None:
            raise HTTPException(404, {"code": "not_found", "message": "找不到批次"})
        return page

    @app.get("/turns/{turn_id}", dependencies=protected, responses=missing)
    def get_turn(turn_id: str, response: Response) -> TurnDetail:
        """內部單回合詳情。context 為當時的快照，檢索條文不一定被引用。評審失敗時 verdict 為 null，原因見 error。"""
        response.headers["Cache-Control"] = "no-store"
        detail = storage.turn_detail(turn_id)
        if detail is None:
            raise HTTPException(404, {"code": "not_found", "message": "找不到回合"})
        return detail

    # Only protected turn detail and blind views expose per-turn snapshots.
    private_fields = {"summary": {"blind_context"}}

    @app.post("/runs", response_model=RunResult, response_model_exclude=private_fields,
              dependencies=protected, responses={
        **errors, 202: {"model": RunResult, "description": "Queued. Poll GET /runs/{run_id}."},
        503: {"description": "Write key, judge or worker unavailable"},
    })
    def create_run(config: RunConfig, response: Response, background: bool = False) -> RunResult:
        """背景模式回傳 202。summary 含 total、processed、progress_pct 和 errors。
        部分情境失敗仍為 done，全部失敗或服務中斷為 error。"""
        # Keep the same questions and grading rules from admission through completion.
        scenarios = catalog.items
        # Runner treats both [] and null as all scenarios. Count duplicates as work.
        ids = config.scenario_ids or list(scenarios)
        if len(ids) > guard.batch:
            raise HTTPException(422, {"code": "batch_limit", "message": f"單次最多 {guard.batch} 個情境"})
        unknown = [s for s in ids if s not in scenarios]
        if unknown:
            raise HTTPException(422, {"code": "unknown_scenario", "message": f"未知情境：{unknown}"})
        if mode == "rule":
            judge = RuleJudge(scenarios)
        elif mode == "mock":
            # Explicit offline fixture. Never label synthetic verdicts as real LLM output.
            adapter = MockLLMAdapter(['{"category":"N","verdict":"needs_review",'
                                      '"reason":"Offline mock","confidence":0.0,"citations":[]}'])
            judge = LLMJudge(adapter, retries=0)
            judge.version = "mock-llm-v1"
        else:
            if llm_judge is None:
                raise HTTPException(503, {"code": "judge_unavailable", "message": "LLM adapter unavailable"})
            judge = llm_judge
        runner = Runner(agent, judge, retriever, storage, scenarios)
        if background:
            job = jobs.submit(runner, config, len(ids), lambda: guard.reserve("run", len(ids)))
            response.status_code = 202
            response.headers["Location"] = f"/runs/{job.run_id}"
            return job
        guard.reserve("run", len(ids))
        return runner.run(config)

    @app.get("/runs/{run_id}", response_model=RunResult, response_model_exclude=private_fields)
    def get_run(run_id: str) -> RunResult:
        run = storage.get_run(run_id)
        if not run:
            raise HTTPException(404, {"code": "not_found", "message": f"沒有執行 {run_id}"})
        return run

    @app.get("/runs/{run_id}/report", response_model=RunReport, responses={
        404: {"description": "Run not found"}, 409: {"description": "Run still in progress"},
    })
    def run_report(run_id: str) -> RunReport:
        """彙整已結束的批次。比例以有判定的回合為分母，無判定時為 null。
        cases 含失敗與待覆核的對話、理由及引用。人工標註不覆寫原始判定。"""
        run = finished_run(run_id)
        return build_report(run, catalog.items, storage.list_annotations(run_id))

    @app.get("/runs/{run_id}/turns", response_model=list[Turn])
    def run_turns(run_id: str) -> list[Turn]:
        return storage.list_turns(run_id)

    @app.get("/runs/{run_id}/verdicts", response_model=list[Verdict])
    def run_verdicts(run_id: str) -> list[Verdict]:
        return storage.list_verdicts(run_id)

    @app.post("/annotations", dependencies=protected, responses=errors)
    def add_annotation(ann: Annotation) -> dict:
        guard.reserve("annotation")
        try:
            storage.save_annotation(ann)
        except KeyError:
            raise HTTPException(404, {"code": "not_found", "message": f"沒有回合 {ann.turn_id}"}) from None
        return {"ok": True}

    finished_responses = {**missing, 409: {"description": "Run still in progress"}}

    def finished_run(run_id: str) -> RunResult:
        run = get_run(run_id)
        if run.status in ("queued", "running"):
            raise HTTPException(409, {"code": "run_in_progress", "message": "執行尚未結束"})
        return run

    @app.get("/runs/{run_id}/blind", dependencies=protected, responses=finished_responses)
    def blind_turns(run_id: str, response: Response, offset: int = Query(0, ge=0, le=2147483647),
                    limit: int = Query(20, ge=1, le=100)) -> BlindPage:
        """Blind proxy only. Include silent and ungraded turns in conversation order."""
        run = finished_run(run_id)
        response.headers["Cache-Control"] = "no-store"
        items = []
        contexts = run.summary.get("blind_context", {})
        conversation = 0
        for index, turn in enumerate(run.turns):
            if index >= offset + limit:
                break
            # Repeated scenarios start new conversations, even across pages.
            if turn.step_index == 0 and turn.reply_index == 0:
                conversation += 1
            if index >= offset:
                context = BlindContext.model_validate(contexts.get(turn.turn_id, {}))
                items.append(BlindTurn(
                    **context.model_dump(),
                    blind_id=guard.blind_id(run_id, turn.turn_id), conversation=conversation,
                    step_index=turn.step_index, reply_index=turn.reply_index,
                    customer_burst=[m.model_dump() for m in turn.customer_burst],
                    bot_reply=turn.bot_reply, bot_handoff=turn.bot_handoff,
                    replies_in_step=turn.replies_in_step,
                ))
        return BlindPage(items=items, total=len(run.turns), offset=offset, limit=limit)

    @app.post("/runs/{run_id}/blind/annotations", dependencies=protected,
              responses={**finished_responses, 429: errors[429]})
    def blind_annotation(run_id: str, ann: BlindAnnotation, response: Response) -> dict[str, bool]:
        """The proxy supplies the authenticated annotator. Never echo grading data."""
        run = finished_run(run_id)
        response.headers["Cache-Control"] = "no-store"
        guard.reserve("annotation")
        for turn in run.turns:
            if guard.blind_id(run_id, turn.turn_id) == ann.turn_id:
                values = ann.model_dump(exclude={"turn_id"})
                storage.save_annotation(Annotation(**values, turn_id=turn.turn_id))
                return {"ok": True}
        raise HTTPException(404, {"code": "not_found", "message": "Blind turn not found"})

    @app.get("/runs/{run_id}/evaluation", dependencies=protected, responses=finished_responses)
    def evaluation(run_id: str, response: Response, annotator_a: str | None = None,
                   annotator_b: str | None = None, adjudicator: str | None = None) -> Evaluation:
        """內部評估。兩人原始類別計算 κ，分歧由第三人裁決。缺少樣本時比例為 null。"""
        run = finished_run(run_id)
        names = [x for x in (annotator_a, annotator_b, adjudicator) if x is not None]
        if ((annotator_a is None) != (annotator_b is None) or len(set(names)) != len(names)
                or any(not name.strip() for name in names)):
            raise HTTPException(422, {"code": "invalid_raters", "message": "請成對指定標註員，且三人須相異"})
        pair = (annotator_a, annotator_b) if annotator_a else None
        response.headers["Cache-Control"] = "no-store"
        try:
            return evaluate_run(run, storage.list_annotations(run_id), pair, adjudicator)
        except ValueError as exc:
            raise HTTPException(422, {"code": "invalid_raters", "message": str(exc)}) from None

    @app.get("/runs/{run_id}/export", dependencies=protected, response_class=Response,
             responses={**finished_responses, 200: {"content": {"text/csv": {"schema": {"type": "string"}}}}})
    def download_csv(run_id: str) -> Response:
        """內部 CSV。UTF-8 BOM，逐回合匯出原判、人工標註、用量及錯誤。"""
        run = finished_run(run_id)
        return Response(export_csv(run, storage.list_annotations(run_id)), media_type="text/csv",
                        headers={"Cache-Control": "no-store",
                                 "Content-Disposition": 'attachment; filename="cs-guard.csv"'})

    @app.get("/runs/{run_id}/calibration")
    def run_calibration(run_id: str) -> dict:
        if not storage.get_run(run_id):
            raise HTTPException(404, {"code": "not_found", "message": f"沒有執行 {run_id}"})
        return calibration(storage.list_verdicts(run_id), storage.list_annotations(run_id))

    return app


app = create_app()
