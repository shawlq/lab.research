"""Analysis Agent executor: planning, review, synthesis."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import yaml

from research_agent.agents.base_agent import (
    dump_text,
    dump_yaml,
    extract_json_block,
    extract_yaml_blocks,
    make_run_spec,
)
from research_agent.config import load_agent_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.workspace.paths import SessionPaths

PERSPECTIVES = {
    "technical_completeness": "Focus on research scope completeness, technical paths, and missing key questions.",
    "critical_analysis": "Focus on contradictions, weak evidence, and unjustified claims.",
    "forward_looking": "Focus on emerging directions and high-value follow-up research.",
}


class AAAgentExecutor:
    def __init__(self, runtime: DefaultAgentRuntime, provider_name: str = "local_qwen") -> None:
        self.runtime = runtime
        self.provider_name = provider_name
        self.config = load_agent_config("aa")

    async def run_planning(
        self,
        paths: SessionPaths,
        *,
        round_id: int,
        perspectives: list[str],
        incremental_tasks: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        brief = (paths.session / "research_brief.md").read_text(encoding="utf-8")
        out_root = paths.role_outputs(round_id, "aa")
        inputs = paths.role_inputs(round_id, "aa")
        dump_text(inputs / "research_brief.md", brief)
        if incremental_tasks:
            dump_yaml(inputs / "incremental_focus.yaml", {"tasks": incremental_tasks})

        # Independent analyses (parallel)
        async def _one(i: int, perspective: str) -> str:
            agent_id = f"AA-{i}"
            work = out_root / agent_id
            work.mkdir(parents=True, exist_ok=True)
            focus = PERSPECTIVES.get(perspective, perspective)
            prior = ""
            if incremental_tasks:
                prior = (
                    "This is an incremental round. Prioritize these gaps/tasks:\n"
                    + yaml.safe_dump(incremental_tasks, allow_unicode=True)
                )
            prompt = f"""Perspective: {perspective}
Guidance: {focus}

Research Brief:
{brief}

{prior}

Produce:
1) Your independent analysis in Markdown
2) A YAML list of search tasks under key `tasks` (array). Each task needs:
   task_id, research_topic, research_question, source_group
   (forum_engineering|academic|video|official_docs|mixed),
   keywords, expected_evidence, priority, deliverables

Return YAML in a fenced code block.
"""
            result = await self.runtime.run_agent(
                make_run_spec(
                    role="aa",
                    instance_id=agent_id,
                    provider_name=self.provider_name,
                    user_prompt=prompt,
                    work_dir=work,
                    temperature=0.3,
                    extra_system=f"Assigned perspective: {perspective}",
                )
            )
            text = result.content if result.success else ""
            dump_text(work / "independent_analysis.md", text or f"(failed: {result.error})")
            return text

        analyses = list(
            await asyncio.gather(
                *[_one(i, p) for i, p in enumerate(perspectives, start=1)]
            )
        )

        # Synthesis
        synth_dir = out_root / "AA-SYNTH"
        synth_dir.mkdir(parents=True, exist_ok=True)
        synth_prompt = f"""Synthesize the following independent AA analyses into unified outputs.

Analyses:
{chr(10).join(f'--- AA ---{chr(10)}{a}' for a in analyses)[:20000]}

Produce:
1) analysis_report.md content
2) YAML with keys:
   - tasks: merged prioritized search tasks (deduplicated)
   - research_gaps: list of {{id, description, priority, rationale}}
Do not create low-value padding tasks.
"""
        synth = await self.runtime.run_agent(
            make_run_spec(
                role="aa",
                instance_id="AA-SYNTH",
                provider_name=self.provider_name,
                user_prompt=synth_prompt,
                work_dir=synth_dir,
            )
        )
        content = synth.content if synth.success else ""
        tasks = self._extract_tasks(content, analyses)
        gaps = self._extract_gaps(content)

        dump_text(
            out_root / "analysis_report.md",
            self._extract_markdown(content) or content or "# Analysis Report\n\n(empty)\n",
        )
        dump_yaml(out_root / "search_tasks.yaml", {"tasks": tasks, "round_id": round_id})
        dump_yaml(out_root / "research_gaps.yaml", {"gaps": gaps, "round_id": round_id})
        # Copy search tasks into SA inputs
        dump_yaml(paths.role_inputs(round_id, "sa") / "search_tasks.yaml", {"tasks": tasks})
        return {"tasks": tasks, "gaps": gaps}

    async def run_review(
        self,
        paths: SessionPaths,
        *,
        round_id: int,
        perspectives: list[str],
    ) -> dict[str, Any]:
        brief = (paths.session / "research_brief.md").read_text(encoding="utf-8")
        report_index = paths.role_outputs(round_id, "ea") / "report" / "index.md"
        report_text = (
            report_index.read_text(encoding="utf-8")
            if report_index.exists()
            else "(report missing)"
        )
        evidence_idx = paths.knowledge / "evidence_index.yaml"
        evidence_text = (
            evidence_idx.read_text(encoding="utf-8") if evidence_idx.exists() else "[]"
        )

        out_root = paths.role_outputs(round_id, "aa")
        review_root = out_root / "review"
        review_root.mkdir(parents=True, exist_ok=True)

        async def _review_one(i: int, perspective: str) -> str:
            agent_id = f"AA-R{i}"
            work = review_root / agent_id
            work.mkdir(parents=True, exist_ok=True)
            focus = PERSPECTIVES.get(perspective, perspective)
            prompt = f"""Perspective: {perspective}
Guidance: {focus}

Research Brief:
{brief[:6000]}

Current report (index):
{report_text[:8000]}

Evidence index:
{evidence_text[:6000]}

Review quality, contradictions, missing details.
Return YAML with:
  quality_score: 1-10
  research_complete: bool
  should_continue: bool
  gaps: [{{id, description, priority, rationale}}]
  next_tasks: [search task objects]
  summary: string
"""
            result = await self.runtime.run_agent(
                make_run_spec(
                    role="aa",
                    instance_id=agent_id,
                    provider_name=self.provider_name,
                    user_prompt=prompt,
                    work_dir=work,
                    extra_system=f"Review perspective: {perspective}",
                )
            )
            text = result.content if result.success else ""
            dump_text(work / "review.md", text)
            return text

        reviews = list(
            await asyncio.gather(
                *[_review_one(i, p) for i, p in enumerate(perspectives, start=1)]
            )
        )

        synth_dir = review_root / "SYNTH"
        synth_dir.mkdir(parents=True, exist_ok=True)
        synth_prompt = f"""Merge AA reviews into one decision package.

Reviews:
{chr(10).join(reviews)[:20000]}

Return YAML:
  research_complete: bool
  should_continue: bool
  status: complete|continue
  quality_score: number
  gaps: [...]
  next_tasks: [...]
  summary: string
"""
        synth = await self.runtime.run_agent(
            make_run_spec(
                role="aa",
                instance_id="AA-REVIEW-SYNTH",
                provider_name=self.provider_name,
                user_prompt=synth_prompt,
                work_dir=synth_dir,
            )
        )
        data = extract_json_block(synth.content if synth.success else "") or {}
        if not isinstance(data, dict):
            data = {}
        gaps = data.get("gaps") or []
        next_tasks = data.get("next_tasks") or data.get("tasks") or []
        if not isinstance(next_tasks, list):
            next_tasks = []
        if not isinstance(gaps, list):
            gaps = []

        # Fallback: if model didn't return structure, continue with medium priority generic gaps
        if not data:
            data = {
                "research_complete": False,
                "should_continue": round_id < 2,
                "status": "continue" if round_id < 2 else "complete",
                "quality_score": 5,
                "summary": "Fallback review due to unstructured model output",
                "gaps": gaps,
                "next_tasks": next_tasks,
            }

        dump_text(
            out_root / "review_result.md",
            f"# Review Result\n\n{data.get('summary', '')}\n\n```yaml\n"
            + yaml.safe_dump(data, allow_unicode=True)
            + "```\n",
        )
        dump_text(
            out_root / "analysis_report.md",
            f"# Round {round_id} Review Analysis\n\n{data.get('summary', '')}\n",
        )
        dump_yaml(out_root / "research_gaps.yaml", {"gaps": gaps, "round_id": round_id})
        dump_yaml(
            out_root / "next_round_tasks.yaml",
            {"tasks": next_tasks, "round_id": round_id},
        )
        return {
            **data,
            "gaps": gaps,
            "next_tasks": next_tasks,
        }

    def _extract_tasks(
        self, synth_content: str, analyses: list[str]
    ) -> list[dict[str, Any]]:
        for blob in [synth_content, *analyses]:
            data = extract_json_block(blob)
            if isinstance(data, dict) and isinstance(data.get("tasks"), list):
                return self._normalize_tasks(data["tasks"])
            for block in extract_yaml_blocks(blob):
                if isinstance(block, dict) and isinstance(block.get("tasks"), list):
                    return self._normalize_tasks(block["tasks"])
                if isinstance(block, list):
                    return self._normalize_tasks(block)
        # deterministic fallback tasks from brief keywords
        return [
            {
                "task_id": "T001",
                "research_topic": "core technical landscape",
                "research_question": "What are the official docs and known constraints?",
                "source_group": "official_docs",
                "keywords": ["official documentation", "compatibility", "migration"],
                "expected_evidence": ["official docs", "known limitations"],
                "priority": "high",
                "deliverables": ["evidence_cards", "search_summary"],
            },
            {
                "task_id": "T002",
                "research_topic": "academic and engineering practice",
                "research_question": "What academic/engineering solutions exist?",
                "source_group": "academic",
                "keywords": ["research paper", "case study", "architecture"],
                "expected_evidence": ["papers", "case studies"],
                "priority": "high",
                "deliverables": ["evidence_cards"],
            },
            {
                "task_id": "T003",
                "research_topic": "video technical talks",
                "research_question": "Are there practical demos or talks?",
                "source_group": "video",
                "keywords": ["tutorial", "talk", "demo"],
                "expected_evidence": ["video metadata"],
                "priority": "medium",
                "deliverables": ["evidence_cards"],
            },
        ]

    def _extract_gaps(self, content: str) -> list[dict[str, Any]]:
        data = extract_json_block(content)
        if isinstance(data, dict) and isinstance(data.get("research_gaps"), list):
            return data["research_gaps"]
        if isinstance(data, dict) and isinstance(data.get("gaps"), list):
            return data["gaps"]
        return []

    @staticmethod
    def _normalize_tasks(tasks: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i, t in enumerate(tasks, start=1):
            if not isinstance(t, dict):
                continue
            out.append(
                {
                    "task_id": t.get("task_id") or f"T{i:03d}",
                    "research_topic": t.get("research_topic") or t.get("topic") or "",
                    "research_question": t.get("research_question")
                    or t.get("question")
                    or "",
                    "source_group": t.get("source_group") or "mixed",
                    "keywords": t.get("keywords") or [],
                    "expected_evidence": t.get("expected_evidence") or [],
                    "priority": t.get("priority") or "medium",
                    "deliverables": t.get("deliverables")
                    or ["evidence_cards", "search_summary"],
                }
            )
        return out

    @staticmethod
    def _extract_markdown(content: str) -> str:
        if not content:
            return ""
        # strip yaml fences for report body preference
        if content.strip().startswith("```"):
            return "# Analysis Report\n\nSee structured YAML in agent raw response.\n"
        return content
