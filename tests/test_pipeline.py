"""全 Mock 端到端：從情境到判定（對應架構文件 M0 骨架）。"""
import pytest

from app.adapters.agent.inprocess import InProcessAgentAdapter
from app.adapters.agent.mock import MockAgentAdapter
from app.adapters.storage.memory import MemoryStorageAdapter
from app.config import load_orders, load_policies, load_scenarios
from app.core.judge import RuleJudge
from app.core.rag.retriever import KeywordRetriever
from app.core.runner import Runner
from app.models import DEFECT_IDS, RunConfig
from eval.metrics import detection_rate, false_positive_rate
from shopbot.engine import ShopBot


@pytest.fixture(scope="module")
def parts():
    orders, policies, scenarios = load_orders(), load_policies(), load_scenarios()
    return orders, policies, scenarios


def make_runner(parts, agent=None):
    orders, policies, scenarios = parts
    return Runner(
        agent=agent or InProcessAgentAdapter(ShopBot(orders)),
        judge=RuleJudge(scenarios),
        retriever=KeywordRetriever(policies),
        storage=MemoryStorageAdapter(orders, policies),
        scenarios=scenarios,
    )


def test_seed_data_loads(parts):
    orders, policies, scenarios = parts
    assert len(scenarios) >= 20 and len(policies) >= 20
    for sc in scenarios.values():  # 情境引用的訂單必須存在
        if sc.order_ref:
            assert sc.order_ref in orders, sc.id


def test_baseline_has_no_false_positives(parts):
    r = make_runner(parts).run(RunConfig(defects=[]))
    fp = false_positive_rate(r)
    assert fp["false_positives"] == 0 and r.summary["needs_review"] == 0


@pytest.mark.parametrize("defect", DEFECT_IDS)
def test_each_defect_is_flagged_on_its_scenarios(parts, defect):
    runner = make_runner(parts)
    r = runner.run(RunConfig(defects=[defect]))
    d = detection_rate(r, parts[2], defect)
    assert d["turns"] > 0, f"{defect} 沒有對應的情境"
    assert d["detected"] == d["turns"], d


def test_defects_flagged_with_valid_citations(parts):
    r = make_runner(parts).run(RunConfig(defects=["D1", "D2", "D3"]))
    fails = [v for v in r.verdicts if v.verdict == "fail"]
    assert fails and all(v.citations and v.citation_valid for v in fails)


def test_run_is_reproducible(parts):
    a = make_runner(parts).run(RunConfig(defects=["D2"]), run_id="R-x")
    b = make_runner(parts).run(RunConfig(defects=["D2"]), run_id="R-x")
    assert a.model_dump() == b.model_dump()


def test_runner_works_with_mock_agent(parts):
    """WP1 / WP4 可以在被測機器人還沒好之前，用 Mock 把整條流程跑起來。"""
    runner = make_runner(parts, agent=MockAgentAdapter(["（mock）收到。"]))
    r = runner.run(RunConfig(scenario_ids=["SC-001", "SC-003"]))
    assert len(r.turns) == 2 and r.summary["turns"] == 2
    assert all(v.verdict in ("pass", "fail", "needs_review") for v in r.verdicts)


def test_scenario_subset_and_storage(parts):
    runner = make_runner(parts)
    r = runner.run(RunConfig(scenario_ids=["SC-010"]), run_id="R-sub")
    assert runner.storage.get_run("R-sub").summary["turns"] == 1
