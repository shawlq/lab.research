"""Search provider abstractions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str
    source_name: str
    source_type: str
    published_at: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class SearchProvider(Protocol):
    name: str
    supported_groups: set[str]

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchHit]: ...
