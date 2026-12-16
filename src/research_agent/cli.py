"""CLI entrypoint."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import click
from rich.console import Console
from rich.pretty import pprint

from research_agent.mac.cli_mac import mac_cli
from research_agent.main_orchestrator import MainOrchestrator

console = Console()


@click.group()
@click.version_option(package_name="research-agent")
def main() -> None:
    """Multi-Agent autonomous research workflow."""


main.add_command(mac_cli)


@main.command("run")
@click.argument("goal")
@click.option("--max-rounds", default=None, type=int, help="Override max research rounds")
@click.option(
    "--provider",
    default=None,
    type=click.Choice(["local_qwen", "opencode"]),
    help="Model provider",
)
@click.option("--task-id", default=None, help="Optional task id slug")
def run_cmd(goal: str, max_rounds: int | None, provider: str | None, task_id: str | None) -> None:
    """Start a new research session from a natural-language goal."""
    orch = MainOrchestrator(provider_name=provider, max_rounds=max_rounds)
    console.print(f"[bold]Starting research session[/bold] provider={orch.provider_name}")
    try:
        paths = asyncio.run(orch.run(goal, task_id=task_id))
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Session failed:[/red] {exc}")
        raise SystemExit(1) from exc
    console.print(f"[green]Session complete:[/green] {paths.root}")
    summary = paths.session / "session_summary.md"
    if summary.exists():
        console.print(f"Summary: {summary}")
    final = paths.final_report()
    console.print(f"Final report dir: {final}")


@main.command("resume")
@click.argument("session_dir", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--provider", default=None, type=click.Choice(["local_qwen", "opencode"]))
@click.option("--max-rounds", default=None, type=int)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Resume even if session status is completed (e.g. false-complete recovery)",
)
def resume_cmd(
    session_dir: Path,
    provider: str | None,
    max_rounds: int | None,
    force: bool,
) -> None:
    """Resume a failed or interrupted session."""
    orch = MainOrchestrator(provider_name=provider, max_rounds=max_rounds)
    try:
        paths = asyncio.run(orch.resume(session_dir, force=force))
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Resume failed:[/red] {exc}")
        raise SystemExit(1) from exc
    state = orch.status(paths.root).get("state") or {}
    if state.get("status") == "failed":
        console.print(f"[red]Session failed:[/red] {paths.root}")
        raise SystemExit(1)
    console.print(f"[green]Resume complete:[/green] {paths.root}")


@main.command("status")
@click.argument("session_dir", type=click.Path(exists=True, file_okay=False, path_type=Path))
def status_cmd(session_dir: Path) -> None:
    """Show session state and task registry."""
    orch = MainOrchestrator()
    info = orch.status(session_dir)
    console.print_json(json.dumps(info, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
