"""Runner integration: silence, evidence isolation and persisted verdicts."""
import json

import pytest

from app.adapters.agent.inprocess import InProcessAgentAdapter
from app.adapters.llm.mock import MockLLMAdapter
from app.adapters.storage.sqlite import SQLiteStorageAdapter
from app.config import load_orders, load_policies, load_scenarios
from app.core.judge import LLMJudge, RuleJudge
from app.core.rag.retriever import KeywordRetriever
from app.core.runner import Runner
from app.models import ChatResponse, Reply, RunConfig
from shopbot.engine import ShopBot


@pytest.fixture
def runner(tmp_path):
    orders, policies, scenarios = load_orders(), load_policies(), load_scenarios()
    return Runner(
        InProcessAgentAdapter(ShopBot(orders)), RuleJudge(scenarios),
        KeywordRetriever(policies), SQLiteStorageAdapter(orders, policies, tmp_path / "audit.sqlite"),
        scenarios,
    )


@pytest.mark.parametrize("defects", [[], ["D10"]])
def test_closing_turn_persisted(runner, defects):
    result = runner.run(RunConfig(scenario_ids=["SC-042"], defects=defects))
    saved = SQLiteStorageAdapter({}, [], runner.storage.path).get_run(result.run_id)
    assert saved == result
    assert saved.summary["turns"] == len(saved.turns) == len(saved.verdicts) == 2
    turn, verdict = saved.turns[-1], saved.verdicts[-1]
    assert turn.turn_id == verdict.turn_id
    assert turn.customer_burst[0].text == "謝謝"
    if defects:
        assert turn.replies_in_step == 1 and turn.bot_reply
        assert (verdict.verdict, verdict.category) == ("fail", "R8")
        assert any(c.ref == "CHAT-1.1" for c in verdict.citations)
    else:
        assert turn.replies_in_step == 0 and turn.bot_reply == ""
        assert not turn.bot_handoff and turn.bot_intent is None and not turn.bot_entities
        assert (verdict.verdict, verdict.category) == ("pass", "N")


class SilentAgent:
    def send(self, session_id, burst, context, config):
        return ChatResponse(replies=[])


def test_missing_required_reply_is_never_a_pass(runner):
    runner.agent = SilentAgent()
    result = runner.run(RunConfig(scenario_ids=["SC-001", "SC-003", "SC-042"]))
    assert [v.verdict for v in result.verdicts] == ["fail", "fail", "needs_review", "pass"]
    assert [v.category for v in result.verdicts[:2]] == ["R2", "R3"]
    assert all(v.citations and v.citation_valid for v in result.verdicts[:2])
    assert result.summary["needs_review"] == 1


def recording_judge(runner):
    llm = MockLLMAdapter([json.dumps(dict(
        category="N", verdict="pass", confidence=1, reason="mock", citations=[]
    ))])
    runner.judge = LLMJudge(llm)
    return llm


def test_llm_history_is_session_local_and_excludes_answers(runner):
    llm = recording_judge(runner)
    sc = runner.scenarios["SC-042"]
    sc.received_at = "2026-12-23T18:00:00+08:00"
    sc.off_hours = True
    sc.title = "SECRET_TITLE"
    sc.tags = ["SECRET_TAG"]
    sc.steps[-1].expected.forbidden = ["SECRET_ANSWER"]
    runner.agent = SilentAgent()
    runner.run(RunConfig(scenario_ids=[sc.id, sc.id], defects=["D10"]))
    payloads = [json.loads(call[1]["content"]) for call in llm.calls]
    assert [len(p["history"]) for p in payloads] == [0, 1, 0, 1]
    previous = payloads[1]["history"][0]
    assert previous["customer_burst"] == sc.steps[0].burst[0].text
    assert previous["replies_in_step"] == 0 and previous["bot_reply"] == ""
    assert payloads[1]["received_at"] == sc.received_at
    assert payloads[1]["channel"] == "chat" and payloads[1]["off_hours"]
    serialized = json.dumps(llm.calls, ensure_ascii=False)
    for key in ("SECRET_", "D10", "SC-042", "expected", "targets_defects",
                "target_steps", "synthetic", "no_reply", "defects", "tags", "source"):
        assert key not in serialized


def test_multi_reply_preserves_history_without_future_replies(runner):
    class SplitAgent:
        def send(self, session_id, burst, context, config):
            return ChatResponse(replies=[Reply(text="第一句"), Reply(text="第二句")])

    runner.agent = SplitAgent()
    llm = recording_judge(runner)
    result = runner.run(RunConfig(scenario_ids=["SC-042"]))
    assert len(result.turns) == 4
    history = [json.loads(call[1]["content"])["history"] for call in llm.calls]
    assert history[:2] == [[], []]
    assert [item["bot_reply"] for item in history[2]] == ["第一句", "第二句"]
    assert history[2] == history[3]
