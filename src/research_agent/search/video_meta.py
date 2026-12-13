"""Video metadata search (YouTube Data API + DuckDuckGo-like web fallback via Tavily-shaped results)."""

from __future__ import annotations

import os
from urllib.parse import quote_plus

import httpx

from research_agent.search.base import SearchHit
from research_agent.search.web_ddg import DuckDuckGoWebSearchProvider
from research_agent.search.web_tavily import TavilyWebSearchProvider


class VideoMetaProvider:
    name = "video_meta"
    supported_groups = {"video", "mixed"}

    def __init__(self) -> None:
        self.youtube_key = os.environ.get("YOUTUBE_API_KEY", "")
        self.web = TavilyWebSearchProvider()
        self.ddg = DuckDuckGoWebSearchProvider()

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        hits: list[SearchHit] = []
        if self.youtube_key:
            hits.extend(await self._youtube_search(query, max_results=max_results))
        # Supplement with site-restricted web search for Bilibili / YouTube
        web_query = f"{query} (site:youtube.com OR site:bilibili.com)"
        web_hits = await self.web.search(web_query, max_results=max_results)
        if not web_hits:
            web_hits = await self.ddg.search(web_query, max_results=max_results)
        for h in web_hits:
            h.source_type = "video"
            hits.append(h)
        # Dedup by URL
        seen: set[str] = set()
        unique: list[SearchHit] = []
        for h in hits:
            key = h.url.rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            unique.append(h)
        return unique[:max_results]

    async def _youtube_search(self, query: str, *, max_results: int) -> list[SearchHit]:
        params = {
            "part": "snippet",
            "q": query,
            "type": "video",
            "maxResults": max_results,
            "key": self.youtube_key,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(
                "https://www.googleapis.com/youtube/v3/search", params=params
            )
            if resp.status_code >= 400:
                return []
            data = resp.json()
        hits: list[SearchHit] = []
        for item in data.get("items") or []:
            vid = ((item.get("id") or {}).get("videoId")) or ""
            sn = item.get("snippet") or {}
            if not vid:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            hits.append(
                SearchHit(
                    title=sn.get("title") or url,
                    url=url,
                    snippet=sn.get("description") or "",
                    source_name="YouTube",
                    source_type="video",
                    published_at=sn.get("publishedAt"),
                    raw=item,
                )
            )
        return hits


# silence unused import warning if quote_plus unused in some paths
_ = quote_plus
