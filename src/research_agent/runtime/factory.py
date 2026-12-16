"""Build providers and runtime from config."""

from __future__ import annotations

from typing import Any

from research_agent.config import load_providers_config
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.runtime.openai_compatible import OpenAICompatibleProvider
from research_agent.runtime.opencode_cli import OpenCodeCLIProvider


def build_providers(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = config or load_providers_config()
    providers: dict[str, Any] = {}
    for name, pcfg in (cfg.get("providers") or {}).items():
        ptype = pcfg.get("type")
        if ptype == "openai_compatible":
            providers[name] = OpenAICompatibleProvider(
                name,
                endpoint=pcfg["endpoint"],
                model=pcfg["model"],
                api_key_env=pcfg.get("api_key_env", "LOCAL_LLM_API_KEY"),
                timeout_seconds=int(pcfg.get("timeout_seconds", 300)),
                max_tokens=int(pcfg.get("max_tokens", 8192)),
            )
        elif ptype == "opencode_cli":
            providers[name] = OpenCodeCLIProvider(
                name,
                binary=pcfg.get("binary", "opencode"),
                model=pcfg.get("model", "opencode/deepseek-v4.1-flash-free"),
                timeout_seconds=int(pcfg.get("timeout_seconds", 600)),
            )
        else:
            raise ValueError(f"Unsupported provider type: {ptype}")
    return providers


def build_runtime(config: dict[str, Any] | None = None) -> DefaultAgentRuntime:
    return DefaultAgentRuntime(build_providers(config))
