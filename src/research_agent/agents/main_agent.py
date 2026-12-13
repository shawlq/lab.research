"""Main agent: briefing, round decision, final summary."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from research_agent.agents.base_agent import dump_text, dump_yaml, extract_json_block, make_run_spec
from research_agent.config import load_agent_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.workspace.paths import SessionPaths


class MainAgentExecutor:
    def __init__(self, runtime: DefaultAgentRuntime, provider_name: str = "local_qwen") -> None:
        self.runtime = runtime
        self.provider_name = provider_name
        self.config = load_agent_config("main")

    async def generate_brief(self, paths: SessionPaths, goal: str) -> Path:
        out_dir = paths.session
        work = out_dir / "_main_brief"
        work.mkdir(parents=True, exist_ok=True)
        prompt = f"""Create a detailed Research Brief for the following user goal.

User goal:
{goal}

Write the full Markdown brief to cover:
- original goal
- background
- scope
- boundaries
- core questions
- expected deliverables
- constraints
- initial research directions

Also return the same brief in your response.
"""
        result = await self.runtime.run_agent(
            make_run_spec(
                role="main",
                instance_id="main_brief",
                provider_name=self.provider_name,
                user_prompt=prompt,
                work_dir=work,
                temperature=float(
                    self.config.get("execution", {}).get("temperature", 0.2)
                ),
            )
        )
        if not result.success:
            raise RuntimeError(f"Main brief failed: {result.error}")

        brief_path = out_dir / "research_brief.md"
        content = result.content.strip() or f"# Research Brief\n\n## Original Goal\n\n{goal}\n"
        if not content.startswith("#"):
            content = f"# Research Brief\n\n{content}"
        dump_text(brief_path, content + "\n")
        return brief_path

    async def decide_round(
        self,
        paths: SessionPaths,
        *,
        round_id: int,
        termination: dict[str, Any],
        review_summary: str,
    ) -> dict[str, Any]:
        decision = {
            "round_id": round_id,
            "continue": bool(termination.get("continue")),
            "reason": termination.get("reason"),
            "detail": termination.get("detail"),
            "review_summary": review_summary[:2000],
        }
        out = paths.round_dir(round_id) / "round_decision.yaml"
        dump_yaml(out, decision)
        return decision

    async def final_summary(
        self,
        paths: SessionPaths,
        *,
        goal: str,
        rounds_executed: int,
        final_report_path: Path | None,
        open_questions: str,
        conclusions: str,
    ) -> Path:
        work = paths.session / "_main_summary"
        work.mkdir(parents=True, exist_ok=True)
        # Collect round summaries
        round_bits: list[str] = []
        for r in range(1, rounds_executed + 1):
            rp = paths.round_dir(r) / "round_summary.md"
            if rp.exists():
                round_bits.append(rp.read_text(encoding="utf-8"))
        prompt = f"""Write the final session execution summary in Markdown.

Original goal:
{goal}

Rounds executed: {rounds_executed}
Final report path: {final_report_path or 'N/A'}

Open questions:
{open_questions}

Main conclusions:
{conclusions}

Round notes:
{chr(10).join(round_bits)[:8000]}

Include: original goal, scope, rounds, per-round AA/SA/EA highlights, final report location, conclusions, unresolved issues, execution summary.
"""
        result = await self.runtime.run_agent(
            make_run_spec(
                role="main",
                instance_id="main_summary",
                provider_name=self.provider_name,
                user_prompt=prompt,
                work_dir=work,
            )
        )
        content = result.content if result.success else ""
        if not content.strip():
            content = self._fallback_summary(
                goal, rounds_executed, final_report_path, open_questions, conclusions
            )
        out = paths.session / "session_summary.md"
        dump_text(out, content.strip() + "\n")
        return out

    @staticmethod
    def _fallback_summary(
        goal: str,
        rounds: int,
        report: Path | None,
        open_q: str,
        conclusions: str,
    ) -> str:
        return f"""# Session Summary

## Original Goal
{goal}

## Rounds Executed
{rounds}

## Final Report
{report}

## Main Conclusions
{conclusions}

## Unresolved Questions
{open_q}
"""

    def choose_sa_teams(self, search_tasks: list[dict[str, Any]], max_instances: int = 4) -> list[dict[str, Any]]:
        """Group tasks by source_group into SA instance assignments."""
        groups: dict[str, list[dict[str, Any]]] = {}
        for t in search_tasks:
            g = str(t.get("source_group") or "mixed")
            groups.setdefault(g, []).append(t)
        assignments: list[dict[str, Any]] = []
        for i, (group, tasks) in enumerate(list(groups.items())[:max_instances], start=1):
            assignments.append(
                {
                    "agent_id": f"SA-{i}",
                    "source_group": group,
                    "tasks": tasks,
                }
            )
        if not assignments and search_tasks:
            assignments.append(
                {"agent_id": "SA-1", "source_group": "mixed", "tasks": search_tasks}
            )
        return assignments
