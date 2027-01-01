"""LangGraph node implementations for Stages 1-5."""

from capital_compass.graph.nodes.debate import bear_node, bull_node
from capital_compass.graph.nodes.fact_checker import (
    MAX_VERIFICATION_RETRIES,
    fact_checker_node,
)
from capital_compass.graph.nodes.planner import (
    PlannerFocusOutput,
    apply_plan_decision,
    plan_approval_node,
    planner_node,
    validate_ticker,
)
from capital_compass.graph.nodes.research import (
    fundamentals_node,
    news_node,
    web_research_node,
)
from capital_compass.graph.nodes.synthesizer import SynthesizerOutput, synthesizer_node

__all__ = [
    "MAX_VERIFICATION_RETRIES",
    "PlannerFocusOutput",
    "SynthesizerOutput",
    "apply_plan_decision",
    "bear_node",
    "bull_node",
    "fact_checker_node",
    "fundamentals_node",
    "news_node",
    "plan_approval_node",
    "planner_node",
    "synthesizer_node",
    "validate_ticker",
    "web_research_node",
]
