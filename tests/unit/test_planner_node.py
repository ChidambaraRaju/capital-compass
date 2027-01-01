"""Unit tests for Stage 1 Planner node and HITL Plan Approval interrupt flow."""

from functools import partial
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from capital_compass.graph.nodes.planner import (
    PlannerFocusOutput,
    apply_plan_decision,
    plan_approval_node,
    planner_node,
    validate_ticker,
)
from capital_compass.graph.state import ResearchState
from capital_compass.schemas import HITLPlanDecision, ResearchPlan, SourceStatus


class FakeFinnhubClient:
    def __init__(self, peers: list[str], status: SourceStatus) -> None:
        self._peers = peers
        self._status = status
        self.calls: list[str] = []

    async def get_peers(self, ticker: str, *, max_peers: int = 5) -> tuple[list[str], SourceStatus]:
        self.calls.append(ticker)
        return self._peers[:max_peers], self._status


class FakeStructuredLLM:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.invoke_count = 0

    def with_structured_output(self, schema: type) -> "FakeStructuredLLM":
        return self

    async def ainvoke(self, messages: Any) -> Any:
        self.invoke_count += 1
        return self._response


def test_validate_ticker() -> None:
    assert validate_ticker(" nvda ") == "NVDA"
    assert validate_ticker("brk.b") == "BRK.B"
    with pytest.raises(ValueError, match="Invalid ticker symbol"):
        validate_ticker("NV DA!")


def test_apply_plan_decision_approve_edit_and_cancel() -> None:
    base_plan = ResearchPlan(
        ticker="NVDA",
        peers=["AMD", "INTC"],
        focus_areas=["Valuation vs peers"],
        custom_question="Initial question?",
    )

    approved, cancelled = apply_plan_decision(base_plan, HITLPlanDecision(action="approve"))
    assert cancelled is False
    assert approved == base_plan

    edited, cancelled = apply_plan_decision(
        base_plan,
        HITLPlanDecision(
            action="edit",
            peers=["tsm", "AVGO", "TSM", "NVDA"],
            custom_question="  China export risk?  ",
        ),
    )
    assert cancelled is False
    assert edited.peers == ["TSM", "AVGO"]
    assert edited.custom_question == "China export risk?"

    canceled_plan, cancelled = apply_plan_decision(base_plan, HITLPlanDecision(action="cancel"))
    assert cancelled is True
    assert canceled_plan == base_plan


async def test_planner_node_fetches_peers_and_tracks_degraded_status() -> None:
    finnhub = FakeFinnhubClient(
        [],
        SourceStatus(source="finnhub_peers", ticker="NVDA", status="degraded", error_message="HTTP 429"),
    )
    fake_llm = FakeStructuredLLM(
        PlannerFocusOutput(focus_areas=["AI data center demand", "Valuation vs peers", "Gross margins"])
    )

    update = await planner_node(
        {"ticker": " nvda ", "custom_question": "  China export risk? "},
        finnhub=finnhub,  # type: ignore[arg-type]
        llm=fake_llm,
    )

    assert update["ticker"] == "NVDA"
    assert update["custom_question"] == "China export risk?"
    assert update["cancelled"] is False
    assert update["plan"].peers == []
    assert len(update["plan"].focus_areas) == 3
    assert len(update["degraded_sources"]) == 1
    assert fake_llm.invoke_count == 1


def _build_stage1_test_graph(finnhub: FakeFinnhubClient, fake_llm: FakeStructuredLLM):
    builder = StateGraph(ResearchState)
    builder.add_node("planner", partial(planner_node, finnhub=finnhub, llm=fake_llm))  # type: ignore[arg-type]
    builder.add_node("plan_approval", plan_approval_node)
    builder.add_edge(START, "planner")
    builder.add_edge("planner", "plan_approval")
    builder.add_edge("plan_approval", END)
    return builder.compile(checkpointer=InMemorySaver())


async def test_hitl_plan_approval_interrupts_and_resumes_without_rerunning_planner() -> None:
    finnhub = FakeFinnhubClient(
        ["AMD", "INTC"],
        SourceStatus(source="finnhub_peers", ticker="NVDA", status="ok"),
    )
    fake_llm = FakeStructuredLLM(
        PlannerFocusOutput(focus_areas=["Valuation vs peers", "Data center growth"])
    )
    graph = _build_stage1_test_graph(finnhub, fake_llm)
    config = {"configurable": {"thread_id": "test-hitl-edit"}}

    paused = await graph.ainvoke({"ticker": "NVDA", "auto_approve": False}, config=config)
    assert "__interrupt__" in paused
    assert paused["__interrupt__"][0].value["plan"]["peers"] == ["AMD", "INTC"]
    assert fake_llm.invoke_count == 1
    assert finnhub.calls == ["NVDA"]

    resumed = await graph.ainvoke(
        Command(resume={"action": "edit", "peers": ["AMD", "TSM"], "custom_question": "Export risk?"}),
        config=config,
    )
    assert "__interrupt__" not in resumed
    assert resumed["cancelled"] is False
    assert resumed["plan"].peers == ["AMD", "TSM"]
    assert resumed["plan"].custom_question == "Export risk?"
    # Planner did NOT re-run on resume.
    assert fake_llm.invoke_count == 1
    assert finnhub.calls == ["NVDA"]


async def test_hitl_plan_approval_auto_approve_and_cancel() -> None:
    finnhub = FakeFinnhubClient(
        ["AMD", "AVGO"],
        SourceStatus(source="finnhub_peers", ticker="NVDA", status="ok"),
    )
    fake_llm = FakeStructuredLLM(PlannerFocusOutput(focus_areas=["Valuation", "Growth"]))
    graph = _build_stage1_test_graph(finnhub, fake_llm)

    auto_result = await graph.ainvoke(
        {"ticker": "NVDA", "auto_approve": True},
        config={"configurable": {"thread_id": "test-hitl-auto"}},
    )
    assert "__interrupt__" not in auto_result
    assert auto_result["cancelled"] is False
    assert auto_result["plan"].peers == ["AMD", "AVGO"]

    cancel_cfg = {"configurable": {"thread_id": "test-hitl-cancel"}}
    paused = await graph.ainvoke({"ticker": "NVDA", "auto_approve": False}, config=cancel_cfg)
    assert "__interrupt__" in paused
    resumed = await graph.ainvoke(Command(resume={"action": "cancel"}), config=cancel_cfg)
    assert resumed["cancelled"] is True
