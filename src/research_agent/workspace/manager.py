"""Workspace creation and persistence."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.config import ensure_dir
from research_agent.paths import WORKSPACE_ROOT
from research_agent.workspace.paths import SessionPaths


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return (slug or "research")[:max_len]


class WorkspaceManager:
    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = ensure_dir(workspace_root or WORKSPACE_ROOT)

    def create_session(self, goal: str, *, task_id: str | None = None) -> SessionPaths:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        tid = task_id or _slugify(goal)
        root = ensure_dir(self.workspace_root / f"task_{tid}_{ts}")
        paths = SessionPaths(root=root)
        for p in [
            paths.session,
            paths.rounds,
            paths.knowledge,
            paths.evidence,
            paths.conclusions,
            paths.open_questions,
            paths.reports,
            paths.logs,
            paths.state,
        ]:
            ensure_dir(p)

        (paths.session / "original_request.md").write_text(
            f"# Original Research Request\n\n{goal.strip()}\n",
            encoding="utf-8",
        )
        self.write_yaml(
            paths.session / "session_config.yaml",
            {
                "task_id": tid,
                "created_at": datetime.now().isoformat(),
                "goal": goal.strip(),
                "status": "created",
            },
        )
        self.write_yaml(
            paths.state / "session_state.yaml",
            {
                "task_id": tid,
                "state": "SessionInit",
                "current_round": 0,
                "max_rounds": 5,
                "status": "running",
                "updated_at": datetime.now().isoformat(),
            },
        )
        self.write_yaml(
            paths.state / "task_registry.yaml",
            {"tasks": []},
        )
        return paths

    def load_session(self, session_dir: Path | str) -> SessionPaths:
        root = Path(session_dir).resolve()
        if not root.exists():
            raise FileNotFoundError(f"Session not found: {root}")
        return SessionPaths(root=root)

    def prepare_round(self, paths: SessionPaths, round_id: int) -> Path:
        round_dir = ensure_dir(paths.round_dir(round_id))
        for role in ("aa", "sa", "ea"):
            ensure_dir(paths.role_inputs(round_id, role))
            ensure_dir(paths.role_outputs(round_id, role))
        return round_dir

    def read_state(self, paths: SessionPaths) -> dict[str, Any]:
        return self.read_yaml(paths.state / "session_state.yaml")

    def write_state(self, paths: SessionPaths, state: dict[str, Any]) -> None:
        state = {**state, "updated_at": datetime.now().isoformat()}
        self.write_yaml(paths.state / "session_state.yaml", state)

    def read_registry(self, paths: SessionPaths) -> dict[str, Any]:
        return self.read_yaml(paths.state / "task_registry.yaml")

    def upsert_task(self, paths: SessionPaths, task: dict[str, Any]) -> None:
        registry = self.read_registry(paths)
        tasks = registry.get("tasks", [])
        key = (task.get("round_id"), task.get("stage"), task.get("agent_instance_id"))
        replaced = False
        for i, existing in enumerate(tasks):
            ek = (
                existing.get("round_id"),
                existing.get("stage"),
                existing.get("agent_instance_id"),
            )
            if ek == key:
                tasks[i] = task
                replaced = True
                break
        if not replaced:
            tasks.append(task)
        registry["tasks"] = tasks
        self.write_yaml(paths.state / "task_registry.yaml", registry)

    @staticmethod
    def write_yaml(path: Path, data: Any) -> None:
        ensure_dir(path.parent)
        with path.open("w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)

    @staticmethod
    def read_yaml(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    @staticmethod
    def write_text(path: Path, content: str) -> None:
        ensure_dir(path.parent)
        path.write_text(content, encoding="utf-8")
