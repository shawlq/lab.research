"""Map research-agent internal statuses to MAC standard enums."""

from __future__ import annotations

CLUSTER_STATUS_MAP: dict[str, str] = {
    "created": "Creating",
    "running": "Running",
    "completed": "Completed",
    "failed": "Failed",
    "paused": "Paused",
    "cancelled": "Cancelled",
    "sessioninit": "Creating",
    "briefready": "Running",
    "roundstart": "Running",
    "aaplanining": "Running",
    "aaplanning": "Running",
    "saresearch": "Running",
    "eareport": "Running",
    "aareview": "Running",
    "rounddecide": "Running",
    "finalsummary": "Running",
}

TASK_STATUS_MAP: dict[str, str] = {
    "running": "Running",
    "ok": "Completed",
    "failed": "Failed",
    "pending": "Pending",
    "blocked": "Blocked",
    "cancelled": "Cancelled",
}

AGENT_STATUS_MAP: dict[str, str] = {
    "running": "Running",
    "ok": "Completed",
    "failed": "Failed",
    "pending": "Pending",
}


def map_cluster_status(status: str | None, state: str | None = None) -> str:
    for raw in (status, state):
        if not raw:
            continue
        key = str(raw).strip().lower().replace(" ", "").replace("_", "")
        if key in CLUSTER_STATUS_MAP:
            return CLUSTER_STATUS_MAP[key]
        titled = str(raw).strip()
        if titled in {"Creating", "Running", "Paused", "Completed", "Failed", "Cancelled"}:
            return titled
    return "Running"


def map_task_status(status: str | None) -> str:
    if not status:
        return "Pending"
    key = str(status).strip().lower()
    return TASK_STATUS_MAP.get(key, "Pending")


def map_agent_status(status: str | None, *, cluster_done: bool = False) -> str:
    if not status:
        return "Idle" if cluster_done else "Pending"
    key = str(status).strip().lower()
    return AGENT_STATUS_MAP.get(key, "Idle")


def stage_to_team(stage: str | None, agent_id: str | None = None) -> str | None:
    s = (stage or "").lower()
    aid = (agent_id or "").upper()
    if s.startswith("aa") or aid.startswith("AA"):
        return "AA"
    if s.startswith("sa") or aid.startswith("SA"):
        return "SA"
    if s.startswith("ea") or aid.startswith("EA"):
        return "EA"
    if s in {"brief", "final", "summary"} or aid.startswith("MAIN") or "main" in aid.lower():
        return None
    return None


def stage_to_role(stage: str | None, agent_id: str | None = None) -> str:
    team = stage_to_team(stage, agent_id)
    if team:
        return team.lower()
    return "main"
