"""Runtime abstractions."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class AgentRunSpec:
    role: str
    instance_id: str
    provider_name: str
    system_prompt: str
    user_prompt: str
    work_dir: Path
    temperature: float = 0.3
    tools: list[dict[str, Any]] = field(default_factory=list)
    tool_handlers: dict[str, Any] = field(default_factory=dict)
    max_tool_rounds: int = 6
    timeout_seconds: int = 300
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderResult:
    content: str
    raw: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AgentRunResult:
    success: bool
    content: str
    provider: str
    instance_id: str
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class ModelProvider(Protocol):
    name: str

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
    ) -> ProviderResult: ...


class AgentRuntime(Protocol):
    async def run_agent(self, spec: AgentRunSpec) -> AgentRunResult: ...
