"""arXiv academic search provider."""

from __future__ import annotations

from urllib.parse import quote_plus

import feedparser
import httpx

from research_agent.search.base import SearchHit


class ArxivProvider:
    name = "arxiv"
    supported_groups = {"academic", "mixed"}

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        url = (
            "https://export.arxiv.org/api/query?"
            f"search_query=all:{quote_plus(query)}&start=0&max_results={max_results}"
        )
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            content = resp.text

        feed = feedparser.parse(content)
        hits: list[SearchHit] = []
        for entry in feed.entries:
            link = getattr(entry, "link", "") or ""
            summary = getattr(entry, "summary", "") or ""
            title = getattr(entry, "title", "") or link
            published = getattr(entry, "published", None)
            hits.append(
                SearchHit(
                    title=title.replace("\n", " ").strip(),
                    url=link,
                    snippet=summary.replace("\n", " ").strip()[:1000],
                    source_name="arXiv",
                    source_type="academic_paper",
                    published_at=published,
                    raw={"id": getattr(entry, "id", "")},
                )
            )
        return hits
