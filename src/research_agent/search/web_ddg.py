"""DuckDuckGo HTML fallback search (no API key)."""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from research_agent.search.base import SearchHit
from research_agent.search.web_tavily import _host, _infer_source_type


class DuckDuckGoWebSearchProvider:
    name = "duckduckgo"
    supported_groups = {
        "forum_engineering",
        "official_docs",
        "mixed",
        "technical_blog",
        "video",
    }

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
        }
        params = {"q": query}
        try:
            async with httpx.AsyncClient(timeout=12, follow_redirects=True) as client:
                resp = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params=params,
                    headers=headers,
                )
                if resp.status_code >= 400:
                    return []
                html = resp.text
        except Exception:  # noqa: BLE001
            return []

        hits: list[SearchHit] = []
        # result blocks
        blocks = re.findall(
            r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
            r'class="result__snippet"[^>]*>(.*?)</(?:a|td|div)>',
            html,
            flags=re.I | re.S,
        )
        if not blocks:
            # looser fallback: just anchors
            anchors = re.findall(
                r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                html,
                flags=re.I | re.S,
            )
            blocks = [(u, t, "") for u, t in anchors]

        for href, title, snippet in blocks:
            url = _unwrap_ddg(href)
            if not url.startswith("http"):
                continue
            title_clean = re.sub(r"<[^>]+>", "", unescape(title)).strip()
            snip_clean = re.sub(r"<[^>]+>", "", unescape(snippet)).strip()
            hits.append(
                SearchHit(
                    title=title_clean or url,
                    url=url,
                    snippet=snip_clean[:1000],
                    source_name=_host(url),
                    source_type=_infer_source_type(url),
                )
            )
            if len(hits) >= max_results:
                break
        return hits


def _unwrap_ddg(href: str) -> str:
    # DDG often wraps as /l/?uddg=<urlencoded>
    if "uddg=" in href:
        qs = parse_qs(urlparse(href).query)
        vals = qs.get("uddg") or []
        if vals:
            return unquote(vals[0])
    return unescape(href)
