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


def _parse_structured_candidate(candidate: str) -> Any | None:
    text = candidate.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        pass
    try:
        return yaml.safe_load(text)
    except Exception:  # noqa: BLE001
        return None


def extract_json_block(text: str) -> Any | None:
    """Parse structured payload from model text.

    Prefers fenced blocks that decode to a dict/list. Scans all fences so a
    leading file-tree fence does not hide a later YAML decision package.
    """
    if not text or not str(text).strip():
        return None
    fences = re.findall(r"```(?:json|yaml|yml)?\s*([\s\S]*?)```", text, flags=re.I)
    candidates: list[str] = list(fences) if fences else []
    candidates.append(str(text).strip())

    dicts: list[dict[str, Any]] = []
    lists: list[list[Any]] = []
    other: Any | None = None
    for raw in candidates:
        data = _parse_structured_candidate(raw)
        if isinstance(data, dict):
            dicts.append(data)
        elif isinstance(data, list):
            lists.append(data)
        elif data is not None and other is None:
            other = data
    if dicts:
        # Prefer the richest dict (most keys) — usually the decision package.
        return max(dicts, key=lambda d: len(d))
    if lists:
        return lists[0]
    return other


def extract_structured_dict(
    text: str,
    *,
    required_any_keys: set[str] | None = None,
) -> dict[str, Any] | None:
    """Return the best dict from text matching optional key requirements."""
    required = required_any_keys or set()
    fences = re.findall(r"```(?:json|yaml|yml)?\s*([\s\S]*?)```", text or "", flags=re.I)
    candidates = list(fences) + ([str(text).strip()] if text else [])
    matches: list[dict[str, Any]] = []
    for raw in candidates:
        data = _parse_structured_candidate(raw)
        if not isinstance(data, dict):
            continue
        if required and not (required & set(data.keys())):
            continue
        matches.append(data)
    if not matches:
        # Fall back to any dict from extract_json_block
        data = extract_json_block(text or "")
        return data if isinstance(data, dict) else None
    return max(matches, key=lambda d: (len(required & set(d.keys())), len(d)))


def load_structured_yaml_file(path: Path) -> dict[str, Any] | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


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
