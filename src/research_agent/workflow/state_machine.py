"""Deterministic workflow state transitions."""

from __future__ import annotations

from typing import Any


VALID_TRANSITIONS: dict[str, set[str]] = {
    "SessionInit": {"BriefReady", "Failed"},
    "BriefReady": {"RoundStart", "Failed"},
    "RoundStart": {"AAPlanning", "Failed"},
    "AAPlanning": {"SAResearch", "Failed"},
    "SAResearch": {"EAReport", "Failed"},
    "EAReport": {"AAReview", "Failed"},
    "AAReview": {"RoundDecide", "Failed"},
    "RoundDecide": {"RoundStart", "FinalSummary", "Failed"},
    "FinalSummary": {"Completed", "Failed"},
    "Failed": set(),
    "Completed": set(),
}


class StateMachine:
    def __init__(self, state: str = "SessionInit") -> None:
        self.state = state

    def transition(self, new_state: str) -> str:
        allowed = VALID_TRANSITIONS.get(self.state, set())
        if new_state not in allowed:
            raise ValueError(f"Invalid transition {self.state} -> {new_state}")
        self.state = new_state
        return self.state

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state}
