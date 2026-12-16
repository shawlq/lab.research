"""Round termination / continue decisions."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any


def task_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def decide_termination(
    *,
    current_round: int,
    max_rounds: int,
    review: dict[str, Any],
    new_evidence_count: int,
    next_tasks: list[dict[str, Any]],
    historical_tasks: list[dict[str, Any]],
    saturation_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sat = saturation_cfg or {}
    min_new = int(sat.get("min_new_evidence", 1))
    dup_threshold = float(sat.get("duplicate_task_similarity", 0.85))

    if current_round >= max_rounds:
        return {
            "continue": False,
            "reason": "max_rounds",
            "detail": f"Reached max rounds ({max_rounds})",
        }

    # Explicit research_complete=False wins over should_continue/status ambiguity.
    if review.get("research_complete") is True:
        research_complete = True
    elif review.get("research_complete") is False:
        research_complete = False
    elif review.get("should_continue") is False:
        research_complete = True
    else:
        research_complete = str(review.get("status", "")).lower() in {
            "complete",
            "research_complete",
        }
    if research_complete and not next_tasks:
        return {
            "continue": False,
            "reason": "research_complete",
            "detail": "AA marked research complete",
        }

    # Duplicate task detection
    hist_blobs = [
        " ".join(
            [
                str(t.get("research_question") or ""),
                " ".join(t.get("keywords") or []),
            ]
        )
        for t in historical_tasks
    ]
    if next_tasks and hist_blobs:
        dup_count = 0
        for t in next_tasks:
            blob = " ".join(
                [
                    str(t.get("research_question") or ""),
                    " ".join(t.get("keywords") or []),
                ]
            )
            if any(task_similarity(blob, h) >= dup_threshold for h in hist_blobs):
                dup_count += 1
        if dup_count == len(next_tasks) and new_evidence_count < min_new:
            return {
                "continue": False,
                "reason": "information_saturation",
                "detail": "Next tasks highly duplicate history and little new evidence",
            }

    if new_evidence_count < min_new and not next_tasks:
        return {
            "continue": False,
            "reason": "information_saturation",
            "detail": "No valuable new evidence and no next tasks",
        }

    if not next_tasks:
        return {
            "continue": False,
            "reason": "research_complete",
            "detail": "No next-round tasks proposed",
        }

    return {
        "continue": True,
        "reason": "continue",
        "detail": f"Continue with {len(next_tasks)} next tasks",
    }
