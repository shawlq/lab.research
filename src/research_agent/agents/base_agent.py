"""Shared helpers for role agents."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from research_agent.config import load_agent_config, read_text
from research_agent.paths import AGENTS_DIR, PROJECT_ROOT
from research_agent.runtime.base import AgentRunSpec
from research_agent.workspace.manager import WorkspaceManager


def load_identity(role: str) -> str:
    path = AGENTS_DIR / role / f"{role}_generic" / "identity.md"
    return read_text(path) if path.exists() else f"You are the {role} agent."


def load_skills(role: str) -> str:
    skills_dir = AGENTS_DIR / role / "skills"
    if not skills_dir.exists():
        return ""
    parts: list[str] = []
    for p in sorted(skills_dir.glob("*.md")):
        parts.append(f"## Skill: {p.stem}\n\n{read_text(p)}")
    return "\n\n".join(parts)


def build_system_prompt(role: str, *, extra: str = "") -> str:
    identity = load_identity(role)
    skills = load_skills(role)
    cfg = load_agent_config(role)
    parts = [identity]
    if skills:
        parts.append("# Skills\n\n" + skills)
    parts.append("# Agent Config\n\n```yaml\n" + yaml.safe_dump(cfg, allow_unicode=True) + "```")
    if extra:
        parts.append(extra)
    parts.append(
        "Always write required output files into the working directory. "
        "Prefer YAML/Markdown artifacts over chat-only answers."
    )
    return "\n\n".join(parts)


def extract_json_block(text: str) -> Any | None:
    fence = re.search(r"```(?:json|yaml|yml)?\s*([\s\S]*?)```", text)
    candidate = fence.group(1).strip() if fence else text.strip()
    # try JSON
    try:
        return json.loads(candidate)
    except Exception:  # noqa: BLE001
        pass
    try:
        return yaml.safe_load(candidate)
    except Exception:  # noqa: BLE001
        return None


def extract_yaml_blocks(text: str) -> list[Any]:
    blocks = re.findall(r"```(?:yaml|yml)\s*([\s\S]*?)```", text, flags=re.I)
    results: list[Any] = []
    for b in blocks:
        try:
            data = yaml.safe_load(b)
            if data is not None:
                results.append(data)
        except Exception:  # noqa: BLE001
            continue
    return results


def make_run_spec(
    *,
    role: str,
    instance_id: str,
    provider_name: str,
    user_prompt: str,
    work_dir: Path,
    temperature: float = 0.3,
    tools: list[dict[str, Any]] | None = None,
    tool_handlers: dict[str, Any] | None = None,
    extra_system: str = "",
) -> AgentRunSpec:
    return AgentRunSpec(
        role=role,
        instance_id=instance_id,
        provider_name=provider_name,
        system_prompt=build_system_prompt(role, extra=extra_system),
        user_prompt=user_prompt,
        work_dir=work_dir,
        temperature=temperature,
        tools=tools or [],
        tool_handlers=tool_handlers or {},
    )


def dump_yaml(path: Path, data: Any) -> None:
    WorkspaceManager.write_yaml(path, data)


def dump_text(path: Path, text: str) -> None:
    WorkspaceManager.write_text(path, text)


def project_rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)
