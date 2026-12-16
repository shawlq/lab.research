"""Search Agent executor with real search providers and evidence cards."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.agents.base_agent import dump_text, dump_yaml, extract_json_block, make_run_spec
from research_agent.artifacts.contracts import ArtifactValidator
from research_agent.config import load_agent_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.search.base import SearchHit
from research_agent.search.router import SearchProviderRouter
from research_agent.workspace.paths import SessionPaths


class SAAgentExecutor:
    def __init__(
        self,
        runtime: DefaultAgentRuntime,
        search_router: SearchProviderRouter,
        provider_name: str = "local_qwen",
    ) -> None:
        self.runtime = runtime
        self.search = search_router
        self.provider_name = provider_name
        self.config = load_agent_config("sa")
        self.validator = ArtifactValidator()

    def _existing_fingerprints(self, paths: SessionPaths) -> set[str]:
        fps: set[str] = set()
        for p in paths.evidence.glob("*.yaml"):
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except Exception:  # noqa: BLE001
                continue
            url = str(((data.get("source") or {}).get("url")) or "").rstrip("/")
            title = str(data.get("title") or "")
            if url:
                fps.add(url)
            if title:
                fps.add(hashlib.sha1(title.lower().encode()).hexdigest())
        return fps

    async def run_assignment(
        self,
        paths: SessionPaths,
        *,
        round_id: int,
        assignment: dict[str, Any],
        results_per_query: int = 5,
        evidence_counter_start: int = 1,
    ) -> dict[str, Any]:
        agent_id = assignment["agent_id"]
        tasks = assignment.get("tasks") or []
        out_dir = paths.agent_outputs(round_id, "sa", agent_id)
        evidence_dir = out_dir / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)

        known = self._existing_fingerprints(paths)
        self.validator.set_allowed_urls(self.search.seen_urls)

        all_hits: list[SearchHit] = []
        cards: list[dict[str, Any]] = []
        unresolved: list[str] = []
        sources: list[str] = []
        counter = evidence_counter_start

        brief = ""
        bp = paths.session / "research_brief.md"
        if bp.exists():
            brief = bp.read_text(encoding="utf-8")[:4000]

        task_hit_pairs: list[tuple[dict[str, Any], list[SearchHit]]] = []
        for task in tasks:
            keywords = self._normalize_keywords(
                task.get("keywords") or [task.get("research_question") or ""]
            )
            keywords = self._disambiguate_keywords(keywords, brief=brief, task=task)
            source_group = task.get("source_group") or assignment.get("source_group") or "mixed"
            # Fetch extra then filter noise so reject_if / domain anchors can cull collisions.
            hits = await self.search.search_task(
                keywords=keywords,
                source_group=str(source_group),
                max_results=max(results_per_query * 2, results_per_query),
            )
            fresh: list[SearchHit] = []
            for h in hits:
                if self._is_rejected_hit(h, task=task, brief=brief):
                    continue
                url_key = h.url.rstrip("/")
                title_fp = hashlib.sha1(h.title.lower().encode()).hexdigest()
                if url_key in known or title_fp in known:
                    continue
                known.add(url_key)
                known.add(title_fp)
                fresh.append(h)
                if len(fresh) >= results_per_query:
                    break
            all_hits.extend(fresh)
            if not fresh:
                unresolved.append(
                    f"No new results for task {task.get('task_id')}: {task.get('research_question')}"
                )
                continue
            task_hit_pairs.append((task, fresh))

        if task_hit_pairs:
            hits_payload = []
            allowed: set[str] = set()
            for task, fresh in task_hit_pairs:
                for h in fresh:
                    allowed.add(h.url.rstrip("/"))
                    hits_payload.append(
                        {
                            "task_id": task.get("task_id"),
                            "research_topic": task.get("research_topic"),
                            "title": h.title,
                            "url": h.url,
                            "snippet": h.snippet,
                            "source_name": h.source_name,
                            "source_type": h.source_type,
                            "published_at": h.published_at,
                        }
                    )
            self.validator.set_allowed_urls(allowed | self.search.seen_urls)
            prompt = f"""Convert the following search hits into Evidence Cards.

Research brief excerpt:
{brief}

Search hits (you MUST only use these URLs, never invent URLs):
{yaml.safe_dump(hits_payload, allow_unicode=True)}

Return YAML:
cards:
  - evidence_id: EXXX
    title: ...
    source: {{name, type, url, published_at, accessed_at}}
    research_topic: ...
    key_findings: [...]
    technical_details: [...]
    limitations: [...]
    evidence_quality: high|medium|low
    source_excerpt: ...
    related_questions: [...]

Rules:
- One card per useful hit (skip irrelevant)
- source.url must be copied exactly from hits
- Do not fabricate facts beyond the snippet; mark uncertainty in limitations
"""
            work = out_dir / "extract_batch"
            work.mkdir(parents=True, exist_ok=True)
            result = await self.runtime.run_agent(
                make_run_spec(
                    role="sa",
                    instance_id=f"{agent_id}-extract",
                    provider_name=self.provider_name,
                    user_prompt=prompt,
                    work_dir=work,
                )
            )
            parsed = extract_json_block(result.content if result.success else "") or {}
            raw_cards: list[Any] = []
            if isinstance(parsed, dict):
                raw_cards = parsed.get("cards") or parsed.get("evidence") or []
            if not isinstance(raw_cards, list) or not raw_cards:
                raw_cards = []
                for task, fresh in task_hit_pairs:
                    for h in fresh:
                        raw_cards.append(self._card_from_hit(h, task, counter))
                        counter += 1
            else:
                normalized: list[dict[str, Any]] = []
                all_fresh = [h for _, fresh in task_hit_pairs for h in fresh]
                for item in raw_cards:
                    if not isinstance(item, dict):
                        continue
                    src = dict(item.get("source") or {})
                    url = str(src.get("url") or "").rstrip("/")
                    if url not in allowed:
                        match = next((h for h in all_fresh if h.title == item.get("title")), None)
                        if not match:
                            continue
                        src["url"] = match.url
                        src.setdefault("name", match.source_name)
                        src.setdefault("type", match.source_type)
                    eid = f"E{counter:03d}"
                    counter += 1
                    card = {
                        "evidence_id": eid,
                        "title": item.get("title") or src.get("url") or eid,
                        "source": {
                            "name": src.get("name") or "web",
                            "type": src.get("type") or "other",
                            "url": src.get("url"),
                            "published_at": src.get("published_at"),
                            "accessed_at": datetime.now().isoformat(),
                        },
                        "research_topic": item.get("research_topic") or "",
                        "key_findings": item.get("key_findings") or [],
                        "technical_details": item.get("technical_details") or [],
                        "limitations": item.get("limitations") or [],
                        "evidence_quality": item.get("evidence_quality") or "medium",
                        "cross_validation": item.get("cross_validation")
                        or {"status": "pending", "related_evidence": []},
                        "source_excerpt": item.get("source_excerpt") or "",
                        "related_questions": item.get("related_questions") or [],
                    }
                    if str(card["source"]["url"]).rstrip("/") not in allowed:
                        continue
                    normalized.append(card)
                raw_cards = normalized

            for card in raw_cards:
                eid = card["evidence_id"]
                dump_yaml(evidence_dir / f"{eid}.yaml", card)
                dump_yaml(paths.evidence / f"{eid}.yaml", card)
                cards.append(card)
                sources.append(f"- [{card['title']}]({card['source']['url']})")

        index = {
            "agent_id": agent_id,
            "round_id": round_id,
            "evidence": [
                {
                    "evidence_id": c["evidence_id"],
                    "title": c["title"],
                    "url": c["source"]["url"],
                    "quality": c.get("evidence_quality"),
                }
                for c in cards
            ],
        }
        dump_yaml(out_dir / "evidence_index.yaml", index)
        dump_text(
            out_dir / "search_summary.md",
            f"# Search Summary ({agent_id})\n\n"
            f"- Tasks: {len(tasks)}\n"
            f"- Hits kept: {len(all_hits)}\n"
            f"- Evidence cards: {len(cards)}\n\n"
            f"## Notes\n\n"
            + ("\n".join(f"- {u}" for u in unresolved) if unresolved else "- none")
            + "\n",
        )
        dump_text(
            out_dir / "source_list.md",
            "# Sources\n\n" + ("\n".join(sources) if sources else "- none") + "\n",
        )
        dump_text(
            out_dir / "unresolved_questions.md",
            "# Unresolved Questions\n\n"
            + ("\n".join(f"- {u}" for u in unresolved) if unresolved else "- none")
            + "\n",
        )
        return {
            "agent_id": agent_id,
            "cards": cards,
            "hits": len(all_hits),
            "next_counter": counter,
        }

    @staticmethod
    def _normalize_keywords(keywords: list[Any] | str) -> list[str]:
        if isinstance(keywords, str):
            return [keywords.strip()] if keywords.strip() else []
        out: list[str] = []
        for k in keywords:
            if k is None:
                continue
            s = str(k).strip()
            if not s:
                continue
            # Collapse pathological char-spaced tokens: "Q N X" -> "QNX"
            if " " in s and all(len(p) == 1 for p in s.split()):
                s = "".join(s.split())
            out.append(s)
        return out

    @staticmethod
    def _domain_is_adas(brief: str, task: dict[str, Any]) -> bool:
        blob = " ".join(
            [
                brief or "",
                str(task.get("research_topic") or ""),
                str(task.get("research_question") or ""),
                " ".join(str(x) for x in (task.get("keywords") or [])),
            ]
        ).lower()
        anchors = (
            "智驾",
            "自动驾驶",
            "autonomous driving",
            "adas",
            "orin",
            "thor u",
            "drive thor",
            "tensorrt",
            "量产",
            "soc",
            "bev",
            "occupancy",
        )
        return any(a in blob for a in anchors)

    @classmethod
    def _disambiguate_keywords(
        cls, keywords: list[str], *, brief: str, task: dict[str, Any]
    ) -> list[str]:
        if not keywords or not cls._domain_is_adas(brief, task):
            return keywords
        replacements = (
            ("thor u", "NVIDIA DRIVE Thor U automotive"),
            ("thor", "NVIDIA DRIVE Thor autonomous driving"),
            ("ads", "Huawei ADS autonomous driving MDC"),
            ("华为 ads", "Huawei ADS MDC 智驾"),
        )
        out: list[str] = []
        for kw in keywords:
            s = kw
            low = s.lower()
            # Only rewrite bare/ambiguous tokens; keep already-quoted precise queries.
            if "drive thor" not in low and "thor" in low and "radio" not in low:
                if "nvidia" not in low:
                    s = s.replace("THOR", "NVIDIA DRIVE Thor").replace("Thor", "NVIDIA DRIVE Thor")
                    s = s.replace("thor", "NVIDIA DRIVE Thor")
            if "huawei" not in low and "ads" in low and "mdc" not in low:
                if "beckhoff" not in low:
                    s = s.replace("ADS", "Huawei ADS MDC").replace("ads", "Huawei ADS MDC")
            out.append(s)
            # Keep original as secondary query when rewritten
            if s != kw:
                out.append(kw)
        # Dedup preserve order
        seen: set[str] = set()
        deduped: list[str] = []
        for k in out:
            if k in seen:
                continue
            seen.add(k)
            deduped.append(k)
        return deduped

    @classmethod
    def _is_rejected_hit(
        cls, hit: SearchHit, *, task: dict[str, Any], brief: str
    ) -> bool:
        blob = f"{hit.title} {hit.snippet} {hit.url}".lower()
        reject_patterns = [str(x).lower() for x in (task.get("reject_if") or []) if x]
        # Built-in ADAS collision rejects when researching vehicle SoC deployment
        if cls._domain_is_adas(brief, task):
            reject_patterns.extend(
                [
                    "besiii",
                    "lhcb",
                    "hep-ph",
                    "hep-th",
                    "radio astronomy",
                    "galactic",
                    "beckhoff",
                    "newcomb",
                    "job posting",
                    "short video",
                    "engagement prediction",
                ]
            )
        for pat in reject_patterns:
            if pat and pat in blob:
                return True
        return False

    @staticmethod
    def _card_from_hit(hit: SearchHit, task: dict[str, Any], n: int) -> dict[str, Any]:
        return {
            "evidence_id": f"E{n:03d}",
            "title": hit.title,
            "source": {
                "name": hit.source_name,
                "type": hit.source_type,
                "url": hit.url,
                "published_at": hit.published_at,
                "accessed_at": datetime.now().isoformat(),
            },
            "research_topic": task.get("research_topic") or "",
            "key_findings": [hit.snippet[:300]] if hit.snippet else [],
            "technical_details": [],
            "limitations": ["Extracted from search snippet; full text may be unread"],
            "evidence_quality": "medium",
            "cross_validation": {"status": "pending", "related_evidence": []},
            "source_excerpt": hit.snippet[:1000],
            "related_questions": [task.get("research_question")]
            if task.get("research_question")
            else [],
        }

    def merge_round_evidence(self, paths: SessionPaths, round_id: int) -> dict[str, Any]:
        """Merge SA instance indexes into round + knowledge indexes."""
        sa_out = paths.role_outputs(round_id, "sa")
        merged: list[dict[str, Any]] = []
        for idx in sa_out.glob("*/evidence_index.yaml"):
            data = yaml.safe_load(idx.read_text(encoding="utf-8")) or {}
            merged.extend(data.get("evidence") or [])
        # also scan knowledge evidence dir
        for p in sorted(paths.evidence.glob("E*.yaml")):
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            eid = data.get("evidence_id")
            if eid and not any(x.get("evidence_id") == eid for x in merged):
                merged.append(
                    {
                        "evidence_id": eid,
                        "title": data.get("title"),
                        "url": (data.get("source") or {}).get("url"),
                        "quality": data.get("evidence_quality"),
                    }
                )
        index = {"round_id": round_id, "evidence": merged, "count": len(merged)}
        dump_yaml(sa_out / "evidence_index.yaml", index)
        dump_yaml(paths.knowledge / "evidence_index.yaml", index)
        # merge summaries
        summaries = []
        for p in sa_out.glob("*/search_summary.md"):
            summaries.append(p.read_text(encoding="utf-8"))
        dump_text(sa_out / "search_summary.md", "\n\n".join(summaries) or "# Search Summary\n")
        return index
