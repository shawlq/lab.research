"""Editor Agent: report generation from evidence."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from research_agent.agents.base_agent import dump_text, dump_yaml, extract_json_block, make_run_spec
from research_agent.config import load_agent_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.workspace.paths import SessionPaths


class EAAgentExecutor:
    def __init__(self, runtime: DefaultAgentRuntime, provider_name: str = "local_qwen") -> None:
        self.runtime = runtime
        self.provider_name = provider_name
        self.config = load_agent_config("ea")

    async def run_report(
        self,
        paths: SessionPaths,
        *,
        round_id: int,
        version: int,
    ) -> dict[str, Any]:
        out = paths.role_outputs(round_id, "ea")
        report_dir = out / "report"
        report_dir.mkdir(parents=True, exist_ok=True)

        brief = (paths.session / "research_brief.md").read_text(encoding="utf-8")
        evidence_cards = self._load_evidence(paths)
        evidence_yaml = yaml.safe_dump(evidence_cards, allow_unicode=True)
        prev = ""
        prev_index = paths.report_version(version - 1) / "report" / "index.md"
        if version > 1 and prev_index.exists():
            prev = prev_index.read_text(encoding="utf-8")[:8000]

        work = out / "EA-1"
        work.mkdir(parents=True, exist_ok=True)
        prompt = f"""Generate a chapterized research report from evidence.

Research Brief:
{brief[:6000]}

Evidence cards:
{evidence_yaml[:20000]}

Previous report excerpt (revise/extend if present):
{prev or '(none — create v1)'}

Return YAML:
  index_md: full markdown for report/index.md
  chapters:
    - path: 01_overview/overview.md
      content: markdown
  conclusion_evidence_mapping:
    - conclusion: ...
      evidence_ids: [E001]
  gap_candidates:
    - id: G1
      description: ...
      priority: high|medium|low
  open_questions: [..]
  conclusions: [..]

Rules:
- Cite evidence IDs like [E001] for major claims
- Do not invent URLs
- Mark weak evidence explicitly
"""
        result = await self.runtime.run_agent(
            make_run_spec(
                role="ea",
                instance_id="EA-1",
                provider_name=self.provider_name,
                user_prompt=prompt,
                work_dir=work,
            )
        )
        data = extract_json_block(result.content if result.success else "") or {}
        if not isinstance(data, dict) or not data.get("index_md"):
            data = self._fallback_report(evidence_cards, brief)

        dump_text(report_dir / "index.md", str(data.get("index_md") or "# Report\n"))
        for ch in data.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            rel = ch.get("path") or "chapter.md"
            dump_text(report_dir / rel, str(ch.get("content") or ""))

        mapping = data.get("conclusion_evidence_mapping") or []
        gaps = data.get("gap_candidates") or []
        dump_yaml(out / "conclusion_evidence_mapping.yaml", {"mappings": mapping})
        dump_yaml(out / "gap_candidates.yaml", {"gaps": gaps})
        dump_yaml(
            out / "report_version.yaml",
            {"version": version, "round_id": round_id, "status": "draft"},
        )

        # Archive versioned report (never overwrite)
        version_dir = paths.report_version(version)
        if version_dir.exists():
            shutil.rmtree(version_dir)
        shutil.copytree(out, version_dir)

        # knowledge conclusions / open questions
        dump_yaml(
            paths.conclusions / f"round_{round_id:02d}.yaml",
            {"conclusions": data.get("conclusions") or [], "round_id": round_id},
        )
        dump_text(
            paths.open_questions / f"round_{round_id:02d}.md",
            "# Open Questions\n\n"
            + "\n".join(f"- {q}" for q in (data.get("open_questions") or []))
            + "\n",
        )
        return {
            "version": version,
            "report_dir": str(report_dir),
            "gaps": gaps,
            "conclusions": data.get("conclusions") or [],
            "open_questions": data.get("open_questions") or [],
        }

    def _load_evidence(self, paths: SessionPaths) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        for p in sorted(paths.evidence.glob("E*.yaml")):
            try:
                cards.append(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
            except Exception:  # noqa: BLE001
                continue
        return cards

    def _fallback_report(self, cards: list[dict[str, Any]], brief: str) -> dict[str, Any]:
        refs = []
        findings = []
        mapping = []
        for c in cards:
            eid = c.get("evidence_id")
            title = c.get("title")
            url = (c.get("source") or {}).get("url")
            refs.append(f"- [{eid}] {title} — {url}")
            kfs = c.get("key_findings") or []
            if kfs:
                findings.append(f"- [{eid}] {kfs[0]}")
                mapping.append({"conclusion": kfs[0], "evidence_ids": [eid]})
        index = f"""# Research Report

## Overview

This report is synthesized from collected evidence cards.

Brief excerpt:
{brief[:1500]}

## Key Findings

{chr(10).join(findings) or '- (no findings)'}

## References

{chr(10).join(refs) or '- (none)'}

## Open Questions

- Evidence coverage may be incomplete; further rounds may be required.
"""
        return {
            "index_md": index,
            "chapters": [
                {
                    "path": "01_overview/overview.md",
                    "content": "## Overview\n\nAuto-generated overview from evidence.\n",
                }
            ],
            "conclusion_evidence_mapping": mapping,
            "gap_candidates": [
                {
                    "id": "G1",
                    "description": "Need deeper primary-source verification",
                    "priority": "medium",
                }
            ],
            "open_questions": ["Which claims need stronger primary evidence?"],
            "conclusions": [m["conclusion"] for m in mapping[:5]],
        }

    def publish_final(self, paths: SessionPaths, version: int) -> Path:
        src = paths.report_version(version)
        dest = paths.final_report()
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        return dest
