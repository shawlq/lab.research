"""MAC adapter CLI command group — stdout is JSON only for machine consumption."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
import yaml

from research_agent.mac.events import list_events
from research_agent.mac.mapper import build_snapshot, list_sessions
from research_agent.mac.providers_info import list_providers
from research_agent.mac.runner import resume_session, start_session
from research_agent.mac.stop import stop_session
from research_agent.mac.workspace_api import build_tree, file_bytes, read_file
from research_agent.paths import PROJECT_ROOT


def _emit(data: object) -> None:
    click.echo(json.dumps(data, ensure_ascii=False, default=str))


@click.group("mac")
def mac_cli() -> None:
    """MAC standard monitoring adapter commands (JSON on stdout)."""


@mac_cli.command("info")
def info_cmd() -> None:
    """Print MAC manifest summary."""
    manifest_path = PROJECT_ROOT / "mac.yaml"
    with manifest_path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    providers = list_providers()
    _emit(
        {
            "api_version": data.get("api_version", "1"),
            "id": data.get("id"),
            "name": data.get("name"),
            "type": data.get("type"),
            "description": data.get("description"),
            "capabilities": data.get("capabilities"),
            "workspace": data.get("workspace"),
            "project_root": str(PROJECT_ROOT),
            "providers": providers,
        }
    )


@mac_cli.command("sessions")
def sessions_cmd() -> None:
    """List research sessions."""
    _emit(list_sessions())


@mac_cli.command("providers")
def providers_cmd() -> None:
    """List resolved model providers (id, model, endpoint)."""
    _emit(list_providers())


@mac_cli.command("snapshot")
@click.argument("session")
def snapshot_cmd(session: str) -> None:
    """Emit ClusterSnapshot for a session id or path."""
    _emit(build_snapshot(session))


@mac_cli.command("events")
@click.argument("session")
@click.option("--since", default=None, help="Only events with timestamp > since")
def events_cmd(session: str, since: str | None) -> None:
    """Emit EventEnvelope list."""
    _emit(list_events(session, since=since))


@mac_cli.group("workspace")
def workspace_cli() -> None:
    """Workspace file operations."""


@workspace_cli.command("tree")
@click.argument("session")
@click.option("--max-depth", default=8, type=int)
def workspace_tree_cmd(session: str, max_depth: int) -> None:
    _emit(build_tree(session, max_depth=max_depth))


@workspace_cli.command("file")
@click.argument("session")
@click.argument("path")
def workspace_file_cmd(session: str, path: str) -> None:
    _emit(read_file(session, path))


@workspace_cli.command("download")
@click.argument("session")
@click.argument("path")
@click.option("--out", "out_path", type=click.Path(path_type=Path), default=None)
def workspace_download_cmd(session: str, path: str, out_path: Path | None) -> None:
    """Write file bytes to --out or stdout (binary)."""
    file_path, data = file_bytes(session, path)
    if out_path:
        out_path.write_bytes(data)
        _emit({"ok": True, "path": str(out_path), "bytes": len(data), "source": str(file_path)})
    else:
        sys.stdout.buffer.write(data)


@mac_cli.command("start")
@click.option("--goal", required=True, help="Research goal")
@click.option("--max-rounds", default=None, type=int)
@click.option("--provider", default=None, type=click.Choice(["local_qwen", "opencode"]))
@click.option("--model", default=None, help="Override model id for the chosen provider")
@click.option("--task-id", default=None)
@click.option("--foreground", is_flag=True, help="Run synchronously (blocks until done)")
def start_cmd(
    goal: str,
    max_rounds: int | None,
    provider: str | None,
    model: str | None,
    task_id: str | None,
    foreground: bool,
) -> None:
    result = start_session(
        goal,
        max_rounds=max_rounds,
        provider=provider,
        model=model,
        task_id=task_id,
        background=not foreground,
    )
    _emit(result)


@mac_cli.command("resume")
@click.argument("session")
@click.option("--max-rounds", default=None, type=int)
@click.option("--provider", default=None, type=click.Choice(["local_qwen", "opencode"]))
@click.option("--foreground", is_flag=True)
@click.option("--force", is_flag=True, help="Resume even if marked completed")
def resume_cmd(
    session: str,
    max_rounds: int | None,
    provider: str | None,
    foreground: bool,
    force: bool,
) -> None:
    result = resume_session(
        session,
        max_rounds=max_rounds,
        provider=provider,
        background=not foreground,
        force=force,
    )
    _emit(result)


@mac_cli.command("stop")
@click.argument("session")
@click.option("--reason", default="stopped by user")
def stop_cmd(session: str, reason: str) -> None:
    """Stop a running (or stale) session and mark it Cancelled."""
    _emit(stop_session(session, reason=reason))
