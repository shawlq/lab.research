"""Map research-agent session files to MAC ClusterSnapshot JSON."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from research_agent.mac.status_map import (
    map_agent_status,
    map_cluster_status,
    map_task_status,
    stage_to_role,
    stage_to_team,
)
from research_agent.paths import PROJECT_ROOT, WORKSPACE_ROOT
from research_agent.workspace.manager import WorkspaceManager
from research_agent.workspace.paths import SessionPaths

TEAM_META = {
    "AA": {"name": "Analysis Team", "goal": "Planning, synthesis, and review"},
    "SA": {"name": "Search Team", "goal": "Evidence gathering across sources"},
    "EA": {"name": "Editor Team", "goal": "Report drafting and packaging"},
}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def _resolve_session(session: str | Path) -> SessionPaths:
    p = Path(session)
    if not p.is_absolute():
        # allow session id like task_xxx
        candidate = WORKSPACE_ROOT / p
        if candidate.exists():
            p = candidate
        elif (WORKSPACE_ROOT / session).exists():
            p = WORKSPACE_ROOT / str(session)
    if not p.exists():
        # try as id under workspace
        by_id = WORKSPACE_ROOT / Path(session).name
        if by_id.exists():
            p = by_id
    return WorkspaceManager().load_session(p)


def _process_alive(session_root: Path) -> bool:
    pf = session_root / "05_state" / "mac_runner.pid"
    if not pf.exists():
        return False
    try:
        import json
        import os

        data = json.loads(pf.read_text(encoding="utf-8"))
        os.kill(int(data.get("pid")), 0)
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def _annotate_stale(status: str, state: dict[str, Any], session_root: Path) -> tuple[str, bool]:
    """If marked Running but no live process and idle too long, flag as stale Failed."""
    if status != "Running":
        return status, False
    if _process_alive(session_root):
        return status, False
    updated = state.get("updated_at")
    stale = True
    if updated:
        try:
            from datetime import datetime

            ts = datetime.fromisoformat(str(updated))
            age_s = (datetime.now() - ts).total_seconds()
            # Only auto-mark stale after 10 minutes without a live runner
            stale = age_s > 600
        except ValueError:
            stale = True
    if stale:
        return "Failed", True
    return status, False


def list_sessions(workspace_root: Path | None = None) -> list[dict[str, Any]]:
    root = workspace_root or WORKSPACE_ROOT
    if not root.exists():
        return []
    sessions: list[dict[str, Any]] = []
    for path in sorted(root.glob("task_*"), key=lambda p: p.stat().st_mtime, reverse=True):
        if not path.is_dir():
            continue
        paths = SessionPaths(root=path)
        state = _read_yaml(paths.state / "session_state.yaml")
        cfg = _read_yaml(paths.session / "session_config.yaml")
        status = map_cluster_status(state.get("status") or cfg.get("status"), state.get("state"))
        status, stale = _annotate_stale(status, state, path)
        sessions.append(
            {
                "id": path.name,
                "name": cfg.get("task_id") or path.name,
                "goal": cfg.get("goal"),
                "status": status,
                "current_round": int(state.get("current_round") or 0),
                "max_rounds": state.get("max_rounds"),
                "path": str(path.resolve()),
                "updated_at": state.get("updated_at"),
                "created_at": cfg.get("created_at"),
                "stale": stale,
            }
        )
    return sessions


def _collect_artifacts(paths: SessionPaths, round_id: int, role: str, agent_id: str) -> tuple[list[str], list[str]]:
    out_dir = paths.agent_outputs(round_id, role, agent_id)
    outputs: list[str] = []
    if out_dir.exists():
        for f in sorted(out_dir.rglob("*")):
            if f.is_file():
                outputs.append(str(f.relative_to(paths.root)))
    in_dir = paths.role_inputs(round_id, role)
    inputs: list[str] = []
    if in_dir.exists():
        for f in sorted(in_dir.rglob("*")):
            if f.is_file():
                inputs.append(str(f.relative_to(paths.root)))
    return inputs[:50], outputs[:50]


def _aggregate_agent_status(entries: list[dict[str, Any]], *, cluster_done: bool) -> str:
    if not entries:
        return "Idle" if cluster_done else "Pending"
    statuses = [map_agent_status(e.get("status"), cluster_done=cluster_done) for e in entries]
    if "Failed" in statuses:
        return "Failed"
    if "Running" in statuses:
        return "Running"
    if all(s == "Completed" for s in statuses):
        return "Completed"
    if "Pending" in statuses:
        return "Pending"
    return statuses[-1]


def build_snapshot(session: str | Path) -> dict[str, Any]:
    paths = _resolve_session(session)
    state = _read_yaml(paths.state / "session_state.yaml")
    cfg = _read_yaml(paths.session / "session_config.yaml")
    registry = _read_yaml(paths.state / "task_registry.yaml")
    tasks_raw: list[dict[str, Any]] = list(registry.get("tasks") or [])

    cluster_status = map_cluster_status(state.get("status") or cfg.get("status"), state.get("state"))
    cluster_status, stale = _annotate_stale(cluster_status, state, paths.root)
    process_alive = _process_alive(paths.root)
    cluster_done = cluster_status in {"Completed", "Failed", "Cancelled"}
    provider = state.get("provider") or cfg.get("provider")
    current_round = int(state.get("current_round") or 0)
    max_rounds = state.get("max_rounds")

    # Main agent
    main_entries = [
        t
        for t in tasks_raw
        if stage_to_team(t.get("stage"), t.get("agent_instance_id")) is None
    ]
    main_status = _aggregate_agent_status(main_entries, cluster_done=cluster_done)
    if not main_entries and not cluster_done and cluster_status == "Running":
        main_status = "Running"
    main_agent = {
        "id": "MAIN",
        "name": "Main Agent (Supervisor)",
        "role": "main",
        "team_id": None,
        "is_main": True,
        "status": main_status,
        "current_task": main_entries[-1].get("stage") if main_entries else None,
        "model_provider": provider,
        "model_name": None,
        "runtime": "research-agent",
        "last_active_at": main_entries[-1].get("updated_at") if main_entries else state.get("updated_at"),
        "input_artifacts": [],
        "output_artifacts": [],
        "extensions": {"workflow_state": state.get("state")},
    }

    # Group by team / agent
    team_agents: dict[str, dict[str, list[dict[str, Any]]]] = {"AA": {}, "SA": {}, "EA": {}}
    mac_tasks: list[dict[str, Any]] = []
    rounds_map: dict[int, dict[str, Any]] = {}

    for t in tasks_raw:
        agent_id = str(t.get("agent_instance_id") or "unknown")
        stage = t.get("stage")
        round_id = int(t.get("round_id") or 0)
        team_id = stage_to_team(stage, agent_id)
        role = stage_to_role(stage, agent_id)
        task_id = f"r{round_id}-{stage}-{agent_id}"
        status = map_task_status(t.get("status"))

        inputs, outputs = ([], [])
        if team_id and round_id > 0:
            # normalize agent dir names
            agent_dir = agent_id
            inputs, outputs = _collect_artifacts(paths, round_id, role, agent_dir)

        mac_tasks.append(
            {
                "id": task_id,
                "name": f"{stage} / {agent_id}",
                "description": f"Round {round_id} stage {stage}",
                "round_id": round_id,
                "stage": stage,
                "assignee_agent_id": "MAIN" if team_id is None else agent_id,
                "assignee_team_id": team_id,
                "status": status,
                "attempt": t.get("attempt"),
                "completed_at": t.get("updated_at") if status == "Completed" else None,
                "created_at": t.get("updated_at"),
                "inputs": inputs,
                "outputs": outputs,
                "extensions": {"error": t.get("error")} if t.get("error") else {},
            }
        )

        if round_id not in rounds_map:
            rounds_map[round_id] = {
                "id": f"round_{round_id:02d}",
                "index": round_id,
                "goal": None,
                "status": "Completed" if cluster_done or round_id < current_round else cluster_status,
                "task_ids": [],
                "extensions": {},
            }
        rounds_map[round_id]["task_ids"].append(task_id)

        # round decision / summary
        if round_id > 0:
            decision = _read_yaml(paths.round_dir(round_id) / "round_decision.yaml")
            if decision:
                rounds_map[round_id]["review_result"] = decision.get("reason") or decision.get("detail")
                rounds_map[round_id]["extensions"]["decision"] = decision
            summary_path = paths.round_dir(round_id) / "round_summary.md"
            if summary_path.exists():
                rounds_map[round_id]["extensions"]["summary_path"] = str(
                    summary_path.relative_to(paths.root)
                )

        if team_id:
            team_agents[team_id].setdefault(agent_id, []).append(t)

    teams: list[dict[str, Any]] = []
    for team_id, agents_map in team_agents.items():
        agents: list[dict[str, Any]] = []
        for agent_id, entries in sorted(agents_map.items()):
            latest = entries[-1]
            round_id = int(latest.get("round_id") or 0)
            role = stage_to_role(latest.get("stage"), agent_id)
            inputs, outputs = ([], [])
            if round_id > 0:
                inputs, outputs = _collect_artifacts(paths, round_id, role, agent_id)
            agents.append(
                {
                    "id": agent_id,
                    "name": agent_id,
                    "role": role,
                    "team_id": team_id,
                    "is_main": False,
                    "status": map_agent_status(latest.get("status"), cluster_done=cluster_done),
                    "current_task": latest.get("stage"),
                    "model_provider": provider,
                    "runtime": "research-agent",
                    "last_active_at": latest.get("updated_at"),
                    "input_artifacts": inputs,
                    "output_artifacts": outputs,
                    "extensions": {"attempts": len(entries)},
                }
            )
        # ensure empty teams still appear if configured / rounds exist
        meta = TEAM_META[team_id]
        team_status = _aggregate_agent_status(
            [{"status": a["status"]} for a in agents] if agents else [],
            cluster_done=cluster_done,
        )
        # map Completed agent statuses back through map_agent_status path — agents already have MAC statuses
        if agents:
            raw = [a["status"] for a in agents]
            if "Failed" in raw:
                team_status = "Failed"
            elif "Running" in raw:
                team_status = "Running"
            elif all(s == "Completed" for s in raw):
                team_status = "Completed"
            else:
                team_status = raw[-1]
        else:
            team_status = "Idle" if cluster_done else "Pending"

        if agents or current_round > 0 or paths.rounds.exists():
            teams.append(
                {
                    "id": team_id,
                    "name": meta["name"],
                    "goal": meta["goal"],
                    "status": team_status,
                    "agents": agents,
                }
            )

    # Always include AA/SA/EA when session has rounds
    if paths.rounds.exists() and any(paths.rounds.iterdir()):
        present = {t["id"] for t in teams}
        for team_id, meta in TEAM_META.items():
            if team_id not in present:
                teams.append(
                    {
                        "id": team_id,
                        "name": meta["name"],
                        "goal": meta["goal"],
                        "status": "Idle" if cluster_done else "Pending",
                        "agents": [],
                    }
                )
        # stable order
        order = {"AA": 0, "SA": 1, "EA": 2}
        teams.sort(key=lambda t: order.get(t["id"], 99))

    deliverables = paths.final_report()
    deliverables_path = str(deliverables.relative_to(paths.root)) if deliverables.exists() else None

    checklist: list[dict[str, Any]] = []
    brief = paths.session / "research_brief.md"
    summary = paths.session / "session_summary.md"
    final_idx = deliverables / "report" / "index.md"
    if not final_idx.exists():
        final_idx = deliverables / "index.md"
    checklist.append(
        {
            "id": "brief",
            "description": "Research brief produced",
            "status": "Completed" if brief.exists() else "Pending",
            "evidence": str(brief.relative_to(paths.root)) if brief.exists() else None,
        }
    )
    checklist.append(
        {
            "id": "final_report",
            "description": "Final report delivered",
            "status": "Completed" if final_idx.exists() else ("InProgress" if not cluster_done else "Blocked"),
            "evidence": str(final_idx.relative_to(paths.root)) if final_idx.exists() else None,
        }
    )
    checklist.append(
        {
            "id": "session_summary",
            "description": "Session summary written",
            "status": "Completed" if summary.exists() else "Pending",
            "evidence": str(summary.relative_to(paths.root)) if summary.exists() else None,
        }
    )

    if stale:
        # Surface orphaned "running" agents/tasks as Failed so UI does not pulse forever
        if main_agent.get("status") == "Running":
            main_agent["status"] = "Failed"
        for team in teams:
            if team.get("status") == "Running":
                team["status"] = "Failed"
            for agent in team.get("agents") or []:
                if agent.get("status") == "Running":
                    agent["status"] = "Failed"
                    agent.setdefault("extensions", {})["stale"] = True
        for task in mac_tasks:
            if task.get("status") == "Running":
                task["status"] = "Failed"
                task.setdefault("extensions", {})["stale"] = True

    return {
        "id": paths.root.name,
        "name": cfg.get("task_id") or paths.root.name,
        "type": "Research",
        "goal": cfg.get("goal"),
        "status": cluster_status,
        "current_round": current_round,
        "max_rounds": max_rounds,
        "main_agent": main_agent,
        "teams": teams,
        "tasks": mac_tasks,
        "rounds": [rounds_map[k] for k in sorted(rounds_map.keys())],
        "checklist": checklist,
        "workspace_root": str(paths.root.resolve()),
        "deliverables_path": deliverables_path,
        "updated_at": state.get("updated_at"),
        "extensions": {
            "workflow_state": state.get("state"),
            "provider": provider,
            "project_root": str(PROJECT_ROOT),
            "stale": stale,
            "process_alive": process_alive,
            "stop_hint": "Use Stop Session to mark Cancelled and clear stuck Running tasks."
            if stale or (cluster_status == "Running" and not process_alive)
            else None,
        },
    }


def resolve_session_path(session: str | Path) -> Path:
    return _resolve_session(session).root
