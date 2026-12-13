"""Default agent runtime with tool-calling loop."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from research_agent.runtime.base import AgentRunResult, AgentRunSpec, ModelProvider
from research_agent.runtime.opencode_cli import OpenCodeCLIProvider
from research_agent.workspace.manager import WorkspaceManager


class DefaultAgentRuntime:
    def __init__(self, providers: dict[str, ModelProvider]) -> None:
        self.providers = providers

    async def run_agent(self, spec: AgentRunSpec) -> AgentRunResult:
        provider = self.providers.get(spec.provider_name)
        if provider is None:
            return AgentRunResult(
                success=False,
                content="",
                provider=spec.provider_name,
                instance_id=spec.instance_id,
                error=f"Unknown provider: {spec.provider_name}",
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": spec.system_prompt},
            {"role": "user", "content": spec.user_prompt},
        ]
        work_dir = Path(spec.work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

        try:
            # OpenCode path: single-shot CLI invocation
            if isinstance(provider, OpenCodeCLIProvider):
                result = await provider.complete(
                    messages,
                    tools=spec.tools or None,
                    temperature=spec.temperature,
                    work_dir=work_dir,
                )
                meta = {
                    "provider": provider.name,
                    "content_preview": result.content[:2000],
                }
                WorkspaceManager.write_yaml(work_dir / "_run_meta.yaml", meta)
                WorkspaceManager.write_text(
                    work_dir / "_raw_response.md", result.content
                )
                return AgentRunResult(
                    success=True,
                    content=result.content,
                    provider=provider.name,
                    instance_id=spec.instance_id,
                    raw=result.raw,
                )

            # OpenAI-compatible tool loop
            final_content = ""
            raw_last: dict[str, Any] = {}
            for _ in range(spec.max_tool_rounds):
                result = await provider.complete(
                    messages,
                    tools=spec.tools or None,
                    temperature=spec.temperature,
                )
                raw_last = result.raw
                if result.tool_calls:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": result.content or "",
                            "tool_calls": [
                                {
                                    "id": tc["id"],
                                    "type": "function",
                                    "function": {
                                        "name": tc["name"],
                                        "arguments": json.dumps(
                                            tc["arguments"], ensure_ascii=False
                                        ),
                                    },
                                }
                                for tc in result.tool_calls
                            ],
                        }
                    )
                    for tc in result.tool_calls:
                        handler = spec.tool_handlers.get(tc["name"])
                        if handler is None:
                            tool_result = json.dumps(
                                {"error": f"unknown tool {tc['name']}"}
                            )
                        else:
                            maybe = handler(**tc["arguments"])
                            if hasattr(maybe, "__await__"):
                                maybe = await maybe
                            tool_result = (
                                maybe
                                if isinstance(maybe, str)
                                else json.dumps(maybe, ensure_ascii=False, default=str)
                            )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": tool_result,
                            }
                        )
                    continue
                final_content = result.content
                break
            else:
                final_content = result.content or ""

            WorkspaceManager.write_yaml(
                work_dir / "_run_meta.yaml",
                {
                    "provider": provider.name,
                    "content_preview": (final_content or "")[:2000],
                },
            )
            WorkspaceManager.write_text(
                work_dir / "_raw_response.md", final_content or ""
            )
            return AgentRunResult(
                success=True,
                content=final_content or "",
                provider=provider.name,
                instance_id=spec.instance_id,
                raw=raw_last,
            )
        except Exception as exc:  # noqa: BLE001
            return AgentRunResult(
                success=False,
                content="",
                provider=spec.provider_name,
                instance_id=spec.instance_id,
                error=str(exc),
            )
