"""Resolve provider config for MAC monitoring UI."""

from __future__ import annotations

from typing import Any

from research_agent.config import load_env, load_providers_config

PROVIDER_LABELS: dict[str, str] = {
    "local_qwen": "Local Qwen (OpenAI-compatible)",
    "opencode": "OpenCode CLI",
}

PROVIDER_NOTES: dict[str, str] = {
    "local_qwen": "Calls a local OpenAI-compatible endpoint (e.g. vLLM). Model comes from LOCAL_LLM_MODEL.",
    "opencode": "Runs the OpenCode CLI (`opencode run -m provider/model`). Model id comes from OPENCODE_MODEL (e.g. opencode/deepseek-v4.1-flash-free).",
}


def list_providers() -> dict[str, Any]:
    load_env()
    cfg = load_providers_config()
    defaults = cfg.get("defaults") or {}
    default_provider = defaults.get("provider") or "local_qwen"
    providers: list[dict[str, Any]] = []
    for pid, pcfg in (cfg.get("providers") or {}).items():
        ptype = pcfg.get("type") or ""
        entry: dict[str, Any] = {
            "id": pid,
            "label": PROVIDER_LABELS.get(pid, pid),
            "type": ptype,
            "model": pcfg.get("model"),
            "endpoint": pcfg.get("endpoint"),
            "note": PROVIDER_NOTES.get(pid),
            "is_default": pid == default_provider,
        }
        if ptype == "opencode_cli":
            entry["binary"] = pcfg.get("binary")
        providers.append(entry)
    return {"default": default_provider, "providers": providers}
