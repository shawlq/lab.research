"""Top-level orchestrator facade."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from research_agent.config import load_env, load_providers_config, load_workflow_config
from research_agent.runtime.factory import build_runtime
from research_agent.workflow.engine import WorkflowEngine
from research_agent.workspace.manager import WorkspaceManager
from research_agent.workspace.paths import SessionPaths


class MainOrchestrator:
    def __init__(
        self,
        *,
        provider_name: str | None = None,
        max_rounds: int | None = None,
    ) -> None:
        load_env()
        providers_cfg = load_providers_config()
        self.provider_name = provider_name or (
            (providers_cfg.get("defaults") or {}).get("provider") or "local_qwen"
        )
        self.max_rounds = max_rounds
        self.runtime = build_runtime(providers_cfg)
        self.workspace = WorkspaceManager()
        self.workflow_config = load_workflow_config()
        self.engine = WorkflowEngine(
            runtime=self.runtime,
            workspace=self.workspace,
            provider_name=self.provider_name,
            max_rounds=max_rounds,
            workflow_config=self.workflow_config,
        )

    async def run(self, goal: str, *, task_id: str | None = None) -> SessionPaths:
        return await self.engine.run_session(goal, task_id=task_id)

    async def resume(
        self, session_dir: str | Path, *, force: bool = False
    ) -> SessionPaths:
        return await self.engine.resume_session(session_dir, force=force)

    def status(self, session_dir: str | Path) -> dict[str, Any]:
        paths = self.workspace.load_session(session_dir)
        state = self.workspace.read_state(paths)
        registry = self.workspace.read_registry(paths)
        return {
            "session": str(paths.root),
            "state": state,
            "tasks": registry.get("tasks", []),
            "brief": (paths.session / "research_brief.md").exists(),
            "final_report": (paths.final_report() / "report" / "index.md").exists()
            or (paths.final_report() / "index.md").exists(),
            "summary": (paths.session / "session_summary.md").exists(),
        }
