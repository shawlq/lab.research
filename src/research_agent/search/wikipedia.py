"""Wikipedia / MediaWiki open search provider."""

from __future__ import annotations

import httpx

from research_agent.search.base import SearchHit


class WikipediaProvider:
    name = "wikipedia"
    supported_groups = {
        "mixed",
        "official_docs",
        "forum_engineering",
        "technical_blog",
    }

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": max_results,
            "format": "json",
            "utf8": 1,
        }
        headers = {"User-Agent": "research-agent/0.1 (local research workflow)"}
        async with httpx.AsyncClient(timeout=45, follow_redirects=True) as client:
            resp = await client.get(
                "https://en.wikipedia.org/w/api.php", params=params, headers=headers
            )
            if resp.status_code >= 400:
                return []
            data = resp.json()
        hits: list[SearchHit] = []
        for item in (data.get("query") or {}).get("search") or []:
            title = item.get("title") or ""
            if not title:
                continue
            url = "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")
            snippet = (
                (item.get("snippet") or "")
                .replace('<span class="searchmatch">', "")
                .replace("</span>", "")
            )
            hits.append(
                SearchHit(
                    title=title,
                    url=url,
                    snippet=snippet,
                    source_name="Wikipedia",
                    source_type="other",
                    published_at=None,
                    raw=item,
                )
            )
        return hits
