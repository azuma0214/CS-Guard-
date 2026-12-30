"""Map redacted LINE exchanges to the same no-example judge as formal runs."""

from threading import Lock

from app.adapters.llm.factory import make_llm
from app.adapters.llm.gemini import LLMQuotaExceeded
from app.adapters.llm.usage import Usage
from app.config import load_orders, load_policies
from app.core.judge import JudgeContext, LLMJudge
from app.core.line_review import ORDER, Decision, manual, mask
from app.models import Message, Turn

PROMPT = "llm-judge-v1+7592acda"


def _turn(index, exchange):
    return Turn(
        turn_id=f"T-line-{index}",
        run_id="line",
        scenario_id="line",
        step_index=index,
        reply_index=0,
        customer_burst=[Message(text=line) for line in exchange.question.splitlines()],
        bot_reply=exchange.answer,
        bot_handoff=exchange.handoff,
        replies_in_step=int(bool(exchange.answer)),
    )


class LineGeminiJudge:
    version = PROMPT

    def __init__(self, env):
        self.model = env.get("LLM_MODEL", "").strip()
        self.problem = "Gemini 設定不完整，請人工確認"
        self._lock = Lock()
        try:
            if (
                env.get("LLM_PROVIDER", "").lower() != "gemini"
                or int(env.get("LLM_DAILY_CALL_LIMIT") or 0) <= 0
            ):
                return
            self.judge = LLMJudge(make_llm(env), retries=0, few_shot=False)
            if self.judge.version != PROMPT:
                self.problem = "提示版本與定稿不符，已停止自動評分"
                return
            self.orders = load_orders()
            self.clauses = [c.model_dump() for c in load_policies()]
        except Exception:
            # Never expose adapter exceptions, keys or raw prompts in the monitor.
            return
        self.problem = None

    def __call__(self, context):
        if self.problem:
            return manual(self.problem)
        turns = tuple(_turn(i, x) for i, x in enumerate(context))
        ids = next(
            (
                set(ORDER.findall(x.question.upper()))
                for x in reversed(context)
                if ORDER.search(x.question)
            ),
            set(),
        )
        order = self.orders.get(next(iter(ids))) if len(ids) == 1 else None
        evidence = JudgeContext(
            channel="chat", received_at=context[-1].received_at, history=turns[:-1]
        )
        usage = Usage()
        try:
            with self._lock, usage.observe(turns[-1].turn_id):
                v = self.judge.evaluate_with_context(
                    turns[-1], order, self.clauses, evidence
                )
        except LLMQuotaExceeded:
            return manual("Gemini 共用額度已滿或暫時限流")
        except Exception:
            return manual("Gemini 評分失敗，請人工確認")
        model = usage.calls[-1]["model_version"] or self.model
        if v.verdict == "needs_review" or (v.verdict == "pass") != (v.category == "N"):
            # Validation errors can contain raw model output.
            return manual("Gemini 判定需人工確認")._replace(model=model)
        return Decision(
            v.verdict,
            v.category,
            mask(v.reason),
            "、".join(c.ref for c in v.citations) or None,
            tuple(v.secondary),
            model,
        )
