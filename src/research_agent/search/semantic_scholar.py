"""Semantic Scholar free API search."""

from __future__ import annotations

import httpx

from research_agent.search.base import SearchHit


class SemanticScholarProvider:
    name = "semantic_scholar"
    supported_groups = {"academic", "mixed", "official_docs", "forum_engineering"}

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        params = {
            "query": query,
            "limit": max_results,
            "fields": "title,abstract,url,year,externalIds,venue",
        }
        headers = {"User-Agent": "research-agent/0.1"}
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            resp = await client.get(
                "https://api.semanticscholar.org/graph/v1/paper/search",
                params=params,
                headers=headers,
            )
            if resp.status_code >= 400:
                return []
            data = resp.json()
        hits: list[SearchHit] = []
        for item in data.get("data") or []:
            url = item.get("url") or ""
            ext = item.get("externalIds") or {}
            if not url and ext.get("ArXiv"):
                url = f"https://arxiv.org/abs/{ext['ArXiv']}"
            if not url and ext.get("DOI"):
                url = f"https://doi.org/{ext['DOI']}"
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=item.get("title") or url,
                    url=url,
                    snippet=(item.get("abstract") or "")[:1000],
                    source_name=item.get("venue") or "Semantic Scholar",
                    source_type="academic_paper",
                    published_at=str(item.get("year")) if item.get("year") else None,
                    raw=item,
                )
            )
        return hits
