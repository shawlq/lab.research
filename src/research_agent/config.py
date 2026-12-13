"""YAML configuration loading with env interpolation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from research_agent.paths import COMMON_DIR, PROJECT_ROOT, WORKFLOW_DIR

_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::([^}]*))?\}")


def _interpolate(value: str) -> str:
    def repl(match: re.Match[str]) -> str:
        key, default = match.group(1), match.group(2)
        env_val = os.environ.get(key)
        if env_val is not None and env_val != "":
            return env_val
        return default if default is not None else ""

    return _ENV_PATTERN.sub(repl, value)


def _walk_interpolate(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _walk_interpolate(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_interpolate(v) for v in obj]
    if isinstance(obj, str):
        return _interpolate(obj)
    return obj


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return _walk_interpolate(data)


def load_env() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)


def load_providers_config() -> dict[str, Any]:
    return load_yaml(COMMON_DIR / "config" / "providers.yaml")


def load_workflow_config() -> dict[str, Any]:
    base = load_yaml(COMMON_DIR / "config" / "workflow.yaml")
    definition = load_yaml(WORKFLOW_DIR / "workflow_definition.yaml")
    state_machine = load_yaml(WORKFLOW_DIR / "state_machine.yaml")
    return {**base, "definition": definition, "state_machine": state_machine}


def load_agent_config(role: str) -> dict[str, Any]:
    path = PROJECT_ROOT / "agents" / role / "config" / f"{role}.yaml"
    return load_yaml(path)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
