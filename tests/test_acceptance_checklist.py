"""Offline acceptance helpers for AC mapping (does not call LLM)."""

from pathlib import Path

from research_agent.workflow.state_machine import VALID_TRANSITIONS
from research_agent.workflow.termination import decide_termination


def test_state_machine_covers_round_loop():
    assert "RoundStart" in VALID_TRANSITIONS["BriefReady"]
    assert "AAPlanning" in VALID_TRANSITIONS["RoundStart"]
    assert "FinalSummary" in VALID_TRANSITIONS["RoundDecide"]


def test_saturation_stop():
    d = decide_termination(
        current_round=2,
        max_rounds=5,
        review={"should_continue": True},
        new_evidence_count=0,
        next_tasks=[],
        historical_tasks=[{"research_question": "a", "keywords": ["x"]}],
    )
    assert d["continue"] is False


def test_project_layout_exists():
    root = Path(__file__).resolve().parents[1]
    for rel in [
        "agents/main/main_generic/identity.md",
        "agents/aa/aa_generic/identity.md",
        "agents/sa/sa_generic/identity.md",
        "agents/ea/ea_generic/identity.md",
        "common/config/providers.yaml",
        "common/config/workflow.yaml",
        "workflow/workflow_definition.yaml",
        "src/research_agent/cli.py",
    ]:
        assert (root / rel).exists(), rel
