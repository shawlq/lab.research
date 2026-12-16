"""Editor Agent: report generation from evidence."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from research_agent.agents.base_agent import (
    dump_text,
    dump_yaml,
    extract_structured_dict,
    load_structured_yaml_file,
    make_run_spec,
)
from research_agent.agents.errors import StructuredOutputError
from research_agent.config import load_agent_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.workspace.paths import SessionPaths

_STUB_OVERVIEW_MARKERS = (
    "Auto-generated overview from evidence.",
    "This report is synthesized from collected evidence cards.",
)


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

Write chapter markdown files under report/ in the working directory, then return YAML:
  index_md: full markdown for report/index.md (inline text, not a path)
  chapters:
    - path: 01_overview/overview.md
      content: markdown (inline; or omit content if the file already exists under report/)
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
- Always include a non-empty 01_overview/overview.md with real overview prose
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
        data = self._resolve_report_payload(
            work_dir=work,
            content=result.content if result.success else "",
            round_id=round_id,
        )

        index_md = str(data.get("index_md") or "").strip()
        dump_text(report_dir / "index.md", index_md)
        for ch in data.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            rel = self._normalize_chapter_path(str(ch.get("path") or "chapter.md"))
            content = str(ch.get("content") or "").strip()
            if not content:
                continue
            dump_text(report_dir / rel, content)

        # Ensure overview exists and is not a known stub
        overview_path = report_dir / "01_overview" / "overview.md"
        if not overview_path.exists() or self._is_stub_overview(
            overview_path.read_text(encoding="utf-8")
        ):
            # Derive overview from index if chapter missing
            derived = self._derive_overview_from_index(index_md)
            if not derived:
                raise StructuredOutputError(
                    f"EA report missing non-stub overview (round={round_id}, work_dir={work})"
                )
            dump_text(overview_path, derived)

        mapping = data.get("conclusion_evidence_mapping") or []
        gaps = data.get("gap_candidates") or []
        if isinstance(mapping, dict):
            mapping = mapping.get("mappings") or mapping.get("mapping") or []
        if isinstance(gaps, dict):
            gaps = gaps.get("gaps") or []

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

    def _resolve_report_payload(
        self,
        *,
        work_dir: Path,
        content: str,
        round_id: int,
    ) -> dict[str, Any]:
        required = {
            "index_md",
            "chapters",
            "conclusion_evidence_mapping",
            "gap_candidates",
            "conclusions",
            "open_questions",
        }
        parsed = extract_structured_dict(content, required_any_keys=required) or {}
        if not isinstance(parsed, dict):
            parsed = {}

        # Prefer files written by the agent under work_dir
        file_payload = self._load_report_from_workdir(work_dir)
        data = {**parsed, **{k: v for k, v in file_payload.items() if v}}

        # Materialize @file / path-only chapter contents
        chapters = []
        for ch in data.get("chapters") or file_payload.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            rel = self._normalize_chapter_path(str(ch.get("path") or ""))
            body = ch.get("content")
            body_s = str(body).strip() if body is not None else ""
            if body_s in {"", "@file"} or body_s.endswith(".md") and len(body_s) < 200:
                # Treat as path reference into work_dir
                ref = body_s if body_s.endswith(".md") else rel
                resolved = self._read_work_markdown(work_dir, ref or rel)
                if resolved:
                    body_s = resolved
            if not rel:
                continue
            chapters.append({"path": rel, "content": body_s})
        if chapters:
            data["chapters"] = chapters

        index_md = data.get("index_md")
        if isinstance(index_md, str):
            idx = index_md.strip()
            if idx.endswith(".md") and len(idx) < 200 and "\n" not in idx:
                loaded = self._read_work_markdown(work_dir, idx)
                if loaded:
                    data["index_md"] = loaded
            elif not idx and file_payload.get("index_md"):
                data["index_md"] = file_payload["index_md"]

        # Sidecar YAML written by agent
        for name in (
            "conclusion_evidence_mapping.yaml",
            "gap_candidates.yaml",
            "report_bundle.yaml",
        ):
            loaded = load_structured_yaml_file(work_dir / name)
            if not loaded:
                continue
            if "conclusion" in name or "mapping" in name:
                data.setdefault(
                    "conclusion_evidence_mapping",
                    loaded.get("mappings") or loaded.get("conclusion_evidence_mapping") or loaded,
                )
            if "gap" in name:
                data.setdefault(
                    "gap_candidates",
                    loaded.get("gaps") or loaded.get("gap_candidates") or loaded,
                )

        if not str(data.get("index_md") or "").strip():
            raise StructuredOutputError(
                f"EA report produced no recoverable index_md "
                f"(round={round_id}, work_dir={work_dir})"
            )
        return data

    def _load_report_from_workdir(self, work_dir: Path) -> dict[str, Any]:
        report_root = work_dir / "report"
        if not report_root.exists():
            # Sometimes files are written at work_dir root
            report_root = work_dir
        index_path = report_root / "index.md"
        index_md = (
            index_path.read_text(encoding="utf-8") if index_path.exists() else ""
        )
        chapters: list[dict[str, Any]] = []
        for p in sorted(report_root.rglob("*.md")):
            if p.name == "index.md":
                continue
            rel = str(p.relative_to(report_root)).replace("\\", "/")
            chapters.append({"path": rel, "content": p.read_text(encoding="utf-8")})
        payload: dict[str, Any] = {}
        if index_md.strip():
            payload["index_md"] = index_md
        if chapters:
            payload["chapters"] = chapters

        mapping = load_structured_yaml_file(work_dir / "conclusion_evidence_mapping.yaml")
        if mapping:
            payload["conclusion_evidence_mapping"] = (
                mapping.get("mappings") or mapping.get("conclusion_evidence_mapping") or mapping
            )
        gaps = load_structured_yaml_file(work_dir / "gap_candidates.yaml")
        if gaps:
            payload["gap_candidates"] = gaps.get("gaps") or gaps.get("gap_candidates") or gaps
        return payload

    @staticmethod
    def _normalize_chapter_path(path: str) -> str:
        rel = path.strip().lstrip("./")
        if rel.startswith("report/"):
            rel = rel[len("report/") :]
        return rel

    def _read_work_markdown(self, work_dir: Path, rel: str) -> str:
        rel_n = self._normalize_chapter_path(rel)
        for candidate in (
            work_dir / rel_n,
            work_dir / "report" / rel_n,
            work_dir / rel,
        ):
            if candidate.exists() and candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        return ""

    @staticmethod
    def _is_stub_overview(text: str) -> bool:
        body = (text or "").strip()
        if len(body) < 80:
            return True
        return any(m in body for m in _STUB_OVERVIEW_MARKERS) and len(body) < 200

    @staticmethod
    def _derive_overview_from_index(index_md: str) -> str:
        text = (index_md or "").strip()
        if not text or len(text) < 80:
            return ""
        # Prefer an Overview section; otherwise use the head of the index.
        lower = text.lower()
        marker = "## overview"
        if marker in lower:
            start = lower.index(marker)
            chunk = text[start:]
            # Cut at next H2 if present
            nxt = chunk.find("\n## ", 3)
            if nxt > 0:
                chunk = chunk[:nxt]
            if len(chunk.strip()) >= 80 and not any(
                m in chunk for m in _STUB_OVERVIEW_MARKERS
            ):
                return chunk.strip() + "\n"
        if any(m in text for m in _STUB_OVERVIEW_MARKERS) and len(text) < 400:
            return ""
        return "## Overview\n\n" + text[:4000].strip() + "\n"

    def _load_evidence(self, paths: SessionPaths) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        for p in sorted(paths.evidence.glob("E*.yaml")):
            try:
                cards.append(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
            except Exception:  # noqa: BLE001
                continue
        return cards

    def publish_final(self, paths: SessionPaths, version: int) -> Path:
        src = paths.report_version(version)
        dest = paths.final_report()
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        # Prefer EA-1 authored report tree when published report/ is a stub shell
        ea1_report = dest / "EA-1" / "report"
        pub_report = dest / "report"
        if ea1_report.exists():
            pub_index = pub_report / "index.md"
            ea_index = ea1_report / "index.md"
            stubby = (not pub_index.exists()) or self._is_stub_overview(
                pub_index.read_text(encoding="utf-8")
                if pub_index.exists()
                else ""
            ) or (
                pub_index.exists()
                and "Auto-generated overview" in pub_index.read_text(encoding="utf-8")
            )
            # Also promote when pub report only has stub overview chapter
            overview = pub_report / "01_overview" / "overview.md"
            if overview.exists() and self._is_stub_overview(
                overview.read_text(encoding="utf-8")
            ):
                stubby = True
            if stubby and ea_index.exists():
                if pub_report.exists():
                    shutil.rmtree(pub_report)
                shutil.copytree(ea1_report, pub_report)
        return dest
