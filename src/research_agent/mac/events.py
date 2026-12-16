"""Build MAC EventEnvelope list from session logs / registry / jsonl."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.mac.mapper import resolve_session_path
from research_agent.mac.status_map import stage_to_role, stage_to_team
from research_agent.workspace.paths import SessionPaths

LOG_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+)\s+\[(?P<level>\w+)\]\s+(?P<msg>.*)$"
)

LANE_MAIN = "Main"
LANES = ("Main", "AA", "SA", "EA")


def _eid(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _parse_ts(ts: str) -> str:
    # Convert "2026-12-13 11:52:15,560" -> iso-ish
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S,%f")
        return dt.isoformat()
    except ValueError:
        return ts


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def _rel_files(root: Path, directory: Path, *, limit: int = 30) -> list[str]:
    if not directory.exists():
        return []
    out: list[str] = []
    for f in sorted(directory.rglob("*")):
        if f.is_file():
            out.append(str(f.relative_to(root)))
            if len(out) >= limit:
                break
    return out


def _task_artifacts(
    paths: SessionPaths, round_id: int | None, stage: str | None, agent_id: str | None
) -> tuple[list[str], list[str]]:
    if not round_id or round_id <= 0:
        return [], []
    role = stage_to_role(stage, agent_id)
    team = stage_to_team(stage, agent_id)
    if not team:
        return [], []
    agent_dir = str(agent_id or "")
    inputs = _rel_files(paths.root, paths.role_inputs(int(round_id), role))
    outputs = _rel_files(paths.root, paths.agent_outputs(int(round_id), role, agent_dir))
    return inputs, outputs


def _interaction(
    *,
    from_lane: str,
    to_lane: str,
    label: str,
    artifacts: list[str] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "from_lane": from_lane,
        "to_lane": to_lane,
        "label": label,
    }
    if artifacts:
        data["artifacts"] = artifacts
    return data


def _humanize_stage(stage: str | None) -> str:
    if not stage:
        return "Task"
    s = str(stage).replace("_", " ").strip()
    # aa_planning -> Planning, sa_research -> Search, etc.
    parts = s.split()
    if len(parts) >= 2 and parts[0].lower() in {"aa", "sa", "ea"}:
        return " ".join(p.capitalize() for p in parts[1:])
    return s.title()


def _lane_for_agent(stage: str | None, agent_id: str | None) -> str:
    team = stage_to_team(stage, agent_id)
    return team if team else LANE_MAIN


def _enrich_interaction(event: dict[str, Any], paths: SessionPaths) -> dict[str, Any]:
    """Attach interaction payload when missing (jsonl or newly built events)."""
    payload = dict(event.get("payload") or {})
    if isinstance(payload.get("interaction"), dict):
        event["payload"] = payload
        return event

    etype = str(event.get("type") or "")
    stage = payload.get("stage")
    agent_id = event.get("agent_id")
    round_id = event.get("round_id")
    try:
        round_n = int(round_id) if round_id is not None else None
    except (TypeError, ValueError):
        round_n = None

    lane = _lane_for_agent(str(stage) if stage else None, str(agent_id) if agent_id else None)
    inputs, outputs = _task_artifacts(
        paths, round_n, str(stage) if stage else None, str(agent_id) if agent_id else None
    )
    stage_label = _humanize_stage(str(stage) if stage else None)
    round_part = f"Round {round_n}" if round_n else "Round ?"

    if etype == "agent.started" and lane in {"AA", "SA", "EA"}:
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=lane,
            label=f"Notify {round_part} · Do {stage_label}",
            artifacts=inputs or None,
        )
        event["team_id"] = event.get("team_id") or lane
    elif etype == "agent.completed" and lane in {"AA", "SA", "EA"}:
        payload["interaction"] = _interaction(
            from_lane=lane,
            to_lane=LANE_MAIN,
            label=f"Report · {stage_label}",
            artifacts=outputs or None,
        )
        event["team_id"] = event.get("team_id") or lane
    elif etype == "agent.failed" and lane in {"AA", "SA", "EA"}:
        payload["interaction"] = _interaction(
            from_lane=lane,
            to_lane=LANE_MAIN,
            label=f"Failed · {stage_label}",
        )
        event["team_id"] = event.get("team_id") or lane
    elif etype == "agent.started" and lane == LANE_MAIN:
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label=f"{round_part} · {stage_label}",
        )
    elif etype == "agent.completed" and lane == LANE_MAIN:
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label=f"Done · {stage_label}",
            artifacts=outputs or None,
        )
    elif etype == "round.started":
        rn = round_n or payload.get("round")
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label=f"Round {rn or '?'} start",
        )
    elif etype == "session.created":
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label="Session created",
        )
    elif etype == "session.completed":
        arts: list[str] = []
        try:
            final = paths.final_report()
            if final.is_file():
                arts = [str(final.relative_to(paths.root))]
            elif final.is_dir():
                arts = _rel_files(paths.root, final, limit=10)
            else:
                report_dir = paths.root / "report"
                if report_dir.is_dir():
                    arts = _rel_files(paths.root, report_dir, limit=10)
        except Exception:
            arts = []
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label="Session completed",
            artifacts=arts or None,
        )
    elif etype == "session.stopping":
        payload["interaction"] = _interaction(
            from_lane=LANE_MAIN,
            to_lane=LANE_MAIN,
            label="Stopping session",
        )
    elif etype == "workflow.log" and "message" in payload:
        # Keep noisy logs out of the sequence unless they look like milestones
        msg = str(payload.get("message") or "")
        if any(k in msg.lower() for k in ("notify", "dispatch", "assign", "handoff")):
            payload["interaction"] = _interaction(
                from_lane=LANE_MAIN,
                to_lane=LANE_MAIN,
                label=msg[:80],
            )

    event["payload"] = payload
    return event


def _from_workflow_log(paths: SessionPaths, cluster_id: str) -> list[dict[str, Any]]:
    log_path = paths.logs / "workflow.log"
    if not log_path.exists():
        return []
    events: list[dict[str, Any]] = []
    for i, line in enumerate(log_path.read_text(encoding="utf-8", errors="replace").splitlines()):
        m = LOG_LINE_RE.match(line.strip())
        if not m:
            continue
        msg = m.group("msg")
        ts = _parse_ts(m.group("ts"))
        etype = "workflow.log"
        round_id = None
        payload: dict[str, Any] = {"message": msg, "level": m.group("level")}
        if "Round" in msg and "start" in msg.lower():
            etype = "round.started"
            rm = re.search(r"Round\s+(\d+)", msg)
            if rm:
                round_id = int(rm.group(1))
        elif "Session created" in msg:
            etype = "session.created"
        elif "Session completed" in msg:
            etype = "session.completed"
        elif "Stopping" in msg:
            etype = "session.stopping"
        events.append(
            {
                "id": _eid("wf", cluster_id, i, msg),
                "type": etype,
                "timestamp": ts,
                "cluster_id": cluster_id,
                "round_id": round_id,
                "payload": payload,
                "source": "system",
            }
        )
    return events


def _bump_ts_earlier(ts: str, *, micros: int = 1) -> str:
    """Shift ISO timestamp slightly earlier so Notify sorts before Report."""
    try:
        dt = datetime.fromisoformat(ts)
        return (dt.replace(microsecond=max(0, dt.microsecond - micros))).isoformat()
    except ValueError:
        return ts


def _from_registry(paths: SessionPaths, cluster_id: str) -> list[dict[str, Any]]:
    reg_path = paths.state / "task_registry.yaml"
    if not reg_path.exists():
        return []
    with reg_path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    events: list[dict[str, Any]] = []
    for t in data.get("tasks") or []:
        agent_id = t.get("agent_instance_id")
        stage = t.get("stage")
        status = t.get("status")
        round_id = t.get("round_id")
        ts = t.get("updated_at") or datetime.now().isoformat()
        team_id = stage_to_team(stage, agent_id)
        task_id = f"r{round_id}-{stage}-{agent_id}"
        base_payload = {"stage": stage, "status": status, "attempt": t.get("attempt")}

        def _append(etype: str, timestamp: str, *, status_key: str) -> None:
            events.append(
                {
                    "id": _eid("reg", cluster_id, round_id, stage, agent_id, status_key, timestamp),
                    "type": etype,
                    "timestamp": timestamp,
                    "cluster_id": cluster_id,
                    "round_id": round_id,
                    "agent_id": agent_id,
                    "team_id": team_id,
                    "task_id": task_id,
                    "payload": dict(base_payload),
                    "source": "agent",
                }
            )

        if status == "running":
            _append("agent.started", ts, status_key="running")
        elif status == "ok":
            # Historical registry only keeps final status — synthesize Notify then Report.
            if team_id in {"AA", "SA", "EA"}:
                _append("agent.started", _bump_ts_earlier(ts), status_key="started")
            _append("agent.completed", ts, status_key="ok")
        elif status == "failed":
            if team_id in {"AA", "SA", "EA"}:
                _append("agent.started", _bump_ts_earlier(ts), status_key="started")
            _append("agent.failed", ts, status_key="failed")
        else:
            _append("agent.status", ts, status_key=str(status))
    return events


def list_events(session: str | Path, *, since: str | None = None) -> list[dict[str, Any]]:
    root = resolve_session_path(session)
    paths = SessionPaths(root=root)
    cluster_id = root.name

    jsonl_events = _load_jsonl(paths.logs / "mac_events.jsonl")
    if jsonl_events:
        events = jsonl_events
    else:
        events = _from_workflow_log(paths, cluster_id) + _from_registry(paths, cluster_id)

    events = [_enrich_interaction(e, paths) for e in events]

    def sort_key(e: dict[str, Any]) -> str:
        return str(e.get("timestamp") or "")

    events.sort(key=sort_key)

    if since:
        events = [e for e in events if str(e.get("timestamp") or "") > since]
    return events
