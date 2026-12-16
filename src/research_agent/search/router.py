"""Route search queries to providers and track allowlisted URLs."""

from __future__ import annotations

from research_agent.search.arxiv_client import ArxivProvider
from research_agent.search.base import SearchHit
from research_agent.search.docs_seed import CrossrefProvider, NvidiaDocsHintProvider
from research_agent.search.semantic_scholar import SemanticScholarProvider
from research_agent.search.video_meta import VideoMetaProvider
from research_agent.search.web_ddg import DuckDuckGoWebSearchProvider
from research_agent.search.web_tavily import BraveWebSearchProvider, TavilyWebSearchProvider
from research_agent.search.wikipedia import WikipediaProvider


class SearchProviderRouter:
    def __init__(self) -> None:
        # Fast / reliable first; flaky network providers last.
        self.providers = [
            ArxivProvider(),
            SemanticScholarProvider(),
            CrossrefProvider(),
            WikipediaProvider(),
            NvidiaDocsHintProvider(),
            TavilyWebSearchProvider(),
            BraveWebSearchProvider(),
            DuckDuckGoWebSearchProvider(),
            VideoMetaProvider(),
        ]
        self.seen_urls: set[str] = set()

    def register_known_urls(self, urls: set[str] | list[str]) -> None:
        self.seen_urls.update(u.rstrip("/") for u in urls if u)

    def _provider_priority(self, source_group: str):
        # Prefer web/docs for mixed industrial research so arXiv radio-astronomy /
        # particle-physics collisions (THOR, ADS, …) do not dominate the pool.
        preferred = {
            "academic": {"arxiv", "semantic_scholar", "crossref"},
            "video": {"video_meta", "duckduckgo", "tavily"},
            "official_docs": {"nvidia_docs", "wikipedia", "tavily", "duckduckgo", "brave"},
            "forum_engineering": {
                "nvidia_docs",
                "wikipedia",
                "tavily",
                "duckduckgo",
                "brave",
            },
            "mixed": {
                "tavily",
                "brave",
                "duckduckgo",
                "nvidia_docs",
                "wikipedia",
                "video_meta",
            },
        }.get(source_group, set())

        def key(p):
            return (0 if p.name in preferred else 1, p.name)

        return sorted(self.providers, key=key)

    async def search(
        self,
        query: str,
        *,
        source_group: str = "mixed",
        max_results: int = 5,
    ) -> list[SearchHit]:
        unique: list[SearchHit] = []
        local_seen: set[str] = set()

        for provider in self._provider_priority(source_group):
            if (
                source_group not in provider.supported_groups
                and "mixed" not in provider.supported_groups
            ):
                continue
            try:
                results = await provider.search(query, max_results=max_results)
            except Exception:  # noqa: BLE001
                continue
            for h in results:
                key = h.url.rstrip("/")
                if not key or key in local_seen:
                    continue
                local_seen.add(key)
                self.seen_urls.add(key)
                unique.append(h)
                if len(unique) >= max_results:
                    return unique
        return unique

    async def search_task(
        self,
        *,
        keywords: list[str],
        source_group: str,
        max_results: int = 5,
    ) -> list[SearchHit]:
        query = " ".join(k for k in keywords if k).strip()
        if not query:
            return []
        return await self.search(
            query, source_group=source_group, max_results=max_results
        )
