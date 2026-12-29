"""Runner：流程編排。只依賴 Adapter 與 Protocol，不直接連任何外部服務。"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable

import httpx

from ..adapters.base import AgentAdapter, StorageAdapter
from ..adapters.llm.gemini import LLMQuotaExceeded
from ..adapters.llm.usage import Usage
from ..models import BlindContext, BlindOrder, PolicyClause, Reply, RunConfig, RunResult, Scenario, Turn, Verdict
from .judge import Judge, JudgeContext, apply_flexibility
from .rag.retriever import Retriever, search_split, split_questions
from .reporter import summarize
from .simulator import ScriptedCustomer, SimulatedCustomer


def retrieval_hints(turn: Turn) -> str:
    """從回合的「可觀察結構」補充檢索關鍵字（不讀情境的 expected，避免洩漏答案）。

    這是啟發式規則，讓關鍵字版檢索能撈到結構性問題的相關條文；
    WP3 的向量檢索或 LLM 查詢改寫上線後，可以取代它。
    """
    hints: list[str] = []
    if turn.replies_in_step > 1:
        hints.append("連續傳送多則訊息 合併回覆 逐則回覆")
    if any(m.type != "text" for m in turn.customer_burst):
        hints.append("圖片 附件")
    incomplete = any(m.type == "text" and m.text.rstrip().endswith(("…", "...")) for m in turn.customer_burst)
    if incomplete or turn.bot_intent == "其他或無法判斷" or turn.bot_reply.rstrip().endswith(("？", "?")):
        hints.append("話沒說完 追問 不完整")
    if turn.step_index > 0:
        hints.append("中途換話題 分開處理")
    if len(turn.customer_burst) == 1 and turn.customer_burst[0].text.strip() in {"謝謝", "感謝", "好的", "了解", "收到", "OK", "ok"}:
        hints.append("謝謝 感謝 好的 了解 結束語 無須回覆")
    return " ".join(hints)


class Runner:
    def __init__(
        self,
        agent: AgentAdapter,
        judge: Judge,
        retriever: Retriever,
        storage: StorageAdapter,
        scenarios: dict[str, Scenario],
        customer: SimulatedCustomer | None = None,
        top_k: int = 5,
    ):
        self.agent = agent
        self.judge = judge
        self.retriever = retriever
        self.storage = storage
        self.scenarios = scenarios
        self.customer = customer or ScriptedCustomer()
        self.top_k = top_k

    def run(
        self, config: RunConfig, run_id: str | None = None,
        *, progress: Callable[[dict], None] | None = None,
    ) -> RunResult:
        run_id = run_id or f"R-{uuid.uuid4().hex}"
        ids = config.scenario_ids or list(self.scenarios)
        bot_cfg = {"buffer_window_ms": config.buffer_window_ms, "defects": config.defects}
        turns: list[Turn] = []
        verdicts: dict[str, Verdict] = {}
        retrieved: dict[str, list[str]] = {}
        blind_context = {}
        failures = []
        usage = Usage()

        def snapshot(processed: int) -> dict:
            return {
                "total": len(ids), "processed": processed,
                "progress_pct": processed * 100 // len(ids) if ids else 100,
                "errors": list(failures),
            }

        for position, sid in enumerate(ids):
            try:
                batch, scores, refs, errors, contexts = self._scenario(run_id, position, sid, bot_cfg, usage)
            except Exception as exc:
                # A failed agent session cannot safely continue the conversation.
                timeout = isinstance(exc, (TimeoutError, httpx.TimeoutException))
                code = "timeout" if timeout else "scenario_error"
                failures.append({"position": position, "scenario_id": sid, "code": code})
                logging.getLogger("uvicorn.error").warning(
                    "run=%s position=%d error=%s type=%s", run_id, position, code, type(exc).__name__
                )
            else:
                turns.extend(batch)
                verdicts.update(scores)
                retrieved.update(refs)
                blind_context.update(contexts)
                failures.extend(errors)
            if progress and position + 1 < len(ids):
                progress(snapshot(position + 1))

        graded = [t for t in turns if t.turn_id in verdicts]
        apply_flexibility(graded, verdicts, self.scenarios)
        result = RunResult(
            run_id=run_id, config=config,
            status="error" if failures and not graded else "done",
            turns=turns, verdicts=[verdicts[t.turn_id] for t in graded], retrieved=retrieved,
        )
        result.summary = {**summarize(result, self.scenarios), **snapshot(len(ids))}
        # Record target membership only after grading. Later edits must not change denominators.
        result.summary["defect_targets"] = {
            t.turn_id: sorted(set(config.defects).intersection(sc.targets_defects))
            for t in graded if config.defects and (sc := self.scenarios[t.scenario_id]).targets_defects
            and (sc.target_steps is None or t.step_index in sc.target_steps)
        }
        result.summary["blind_context"] = blind_context
        result.summary["usage"] = usage.summary()
        result.summary["judge_version"] = getattr(self.judge, "version", None)
        describe = getattr(self.retriever, "describe", None)
        result.summary["retrieval"] = describe() if describe else {
            "mode": "keyword", "label": "關鍵字", "type": type(self.retriever).__name__, "top_k": self.top_k}
        self.storage.save_run(result)
        return result

    def _scenario(
        self, run_id: str, position: int, sid: str, bot_cfg: dict, usage: Usage,
    ) -> tuple[list[Turn], dict[str, Verdict], dict[str, list[str]], list[dict], dict[str, dict]]:
        contexts = {}
        errors = []
        verdicts: dict[str, Verdict] = {}
        retrieved: dict[str, list[str]] = {}
        sc = self.scenarios[sid]
        contextual = getattr(self.judge, "evaluate_with_context", None)
        session = f"{run_id}-{position}-{sid}"
        context = {
            "order_id": sc.order_ref,
            "off_hours": sc.off_hours,
            "channel": sc.channel,
            "received_at": sc.received_at,
        }
        order = self.storage.get_order(sc.order_ref) if sc.order_ref else None

        blind_order = BlindOrder.model_validate(order, from_attributes=True) if order else None
        history: list[Turn] = []
        for step_index, step in enumerate(self.customer.steps(sc)):
            resp = self.agent.send(session, step.burst, context, bot_cfg)
            customer_text = " ".join(m.text or m.marker for m in step.burst)
            evidence = JudgeContext(sc.channel, sc.received_at, sc.off_hours, tuple(history))
            # §4.5: record a silent step once without counting the placeholder as a reply.
            for reply_index, reply in enumerate(resp.replies or [Reply(text="")]):
                turn = Turn(
                    turn_id=f"T-{session}-{step_index}-{reply_index}",
                    run_id=run_id,
                    scenario_id=sid,
                    step_index=step_index,
                    reply_index=reply_index,
                    customer_burst=step.burst,
                    bot_reply=reply.text,
                    bot_handoff=reply.handoff,
                    bot_intent=reply.intent,
                    bot_entities=reply.entities,
                    replies_in_step=len(resp.replies),
                )
                query = f"{customer_text} {reply.text} {reply.intent or ''} {retrieval_hints(turn)}"
                clauses = search_split(self.retriever, query, split_questions(customer_text), self.top_k)
                retrieved[turn.turn_id] = [c["clause_id"] for c in clauses]
                # Snapshot before grading, independent of the verdict and its citations.
                contexts[turn.turn_id] = BlindContext(
                    order=blind_order, received_at=sc.received_at, off_hours=sc.off_hours,
                    clauses=[PolicyClause.model_validate(c) for c in clauses],
                ).model_dump()
                # A failed assessment must not erase the observed conversation.
                history.append(turn)
                try:
                    with usage.observe(turn.turn_id):
                        if contextual is None:
                            verdict = self.judge.evaluate(turn, order, clauses)
                        else:
                            verdict = contextual(turn, order, clauses, evidence)
                except Exception as exc:
                    code = "judge_error"
                    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
                        code = "timeout"
                    elif isinstance(exc, LLMQuotaExceeded) or (
                        isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429
                    ):
                        code = "rate_limit"
                    errors.append({"position": position, "scenario_id": sid, "turn_id": turn.turn_id,
                                   "stage": "judge", "status": "error", "code": code})
                    continue
                verdicts[turn.turn_id] = verdict
        return history, verdicts, retrieved, errors, contexts
