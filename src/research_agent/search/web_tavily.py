"""Tavily web search provider (Brave/Serper-compatible interface)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from research_agent.search.base import SearchHit


class TavilyWebSearchProvider:
    name = "tavily"
    supported_groups = {
        "forum_engineering",
        "official_docs",
        "mixed",
        "technical_blog",
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("TAVILY_API_KEY", "")

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        if not self.api_key:
            # Graceful fallback: return empty; router may use other providers
            return []

        payload = {
            "api_key": self.api_key,
            "query": query,
            "max_results": max_results,
            "include_answer": False,
            "search_depth": "basic",
        }
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            resp = await client.post("https://api.tavily.com/search", json=payload)
            resp.raise_for_status()
            data = resp.json()

        hits: list[SearchHit] = []
        for item in data.get("results") or []:
            url = item.get("url") or ""
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=item.get("title") or url,
                    url=url,
                    snippet=item.get("content") or item.get("snippet") or "",
                    source_name=item.get("source") or _host(url),
                    source_type=_infer_source_type(url),
                    published_at=item.get("published_date"),
                    raw=item,
                )
            )
        return hits


class BraveWebSearchProvider:
    name = "brave"
    supported_groups = {
        "forum_engineering",
        "official_docs",
        "mixed",
        "technical_blog",
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("BRAVE_API_KEY", "")

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        if not self.api_key:
            return []
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": self.api_key,
        }
        params = {"q": query, "count": max_results}
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                headers=headers,
                params=params,
            )
            resp.raise_for_status()
            data = resp.json()
        hits: list[SearchHit] = []
        for item in (data.get("web") or {}).get("results") or []:
            url = item.get("url") or ""
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=item.get("title") or url,
                    url=url,
                    snippet=item.get("description") or "",
                    source_name=_host(url),
                    source_type=_infer_source_type(url),
                    published_at=None,
                    raw=item,
                )
            )
        return hits


def _host(url: str) -> str:
    try:
        from urllib.parse import urlparse

        return urlparse(url).netloc or "web"
    except Exception:  # noqa: BLE001
        return "web"


def _infer_source_type(url: str) -> str:
    u = url.lower()
    if "arxiv.org" in u:
        return "academic_paper"
    if any(x in u for x in ("github.com", "developer.nvidia.com", "docs.", "qnx.com")):
        return "official_document"
    if any(x in u for x in ("forum", "stackoverflow", "csdn", "zhihu")):
        return "community_discussion"
    if any(x in u for x in ("youtube.com", "bilibili.com")):
        return "video"
    if any(x in u for x in ("medium.com", "blog")):
        return "technical_blog"
    return "engineering_practice"
