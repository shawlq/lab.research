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
from research_agent.workspace.paths import SessionPaths

LOG_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+)\s+\[(?P<level>\w+)\]\s+(?P<msg>.*)$"
)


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
        if status == "running":
            etype = "agent.started"
        elif status == "ok":
            etype = "agent.completed"
        elif status == "failed":
            etype = "agent.failed"
        else:
            etype = "agent.status"
        events.append(
            {
                "id": _eid("reg", cluster_id, round_id, stage, agent_id, status, ts),
                "type": etype,
                "timestamp": ts,
                "cluster_id": cluster_id,
                "round_id": round_id,
                "agent_id": agent_id,
                "task_id": f"r{round_id}-{stage}-{agent_id}",
                "payload": {"stage": stage, "status": status, "attempt": t.get("attempt")},
                "source": "agent",
            }
        )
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

    def sort_key(e: dict[str, Any]) -> str:
        return str(e.get("timestamp") or "")

    events.sort(key=sort_key)

    if since:
        events = [e for e in events if str(e.get("timestamp") or "") > since]
    return events
