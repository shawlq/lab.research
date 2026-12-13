"""Stop / cancel a research session for MAC adapter."""

from __future__ import annotations

import json
import os
import signal
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.mac.mapper import resolve_session_path
from research_agent.mac.runner import is_running
from research_agent.workspace.paths import SessionPaths


def _pid_file(session_root: Path) -> Path:
    return session_root / "05_state" / "mac_runner.pid"


def _read_pid(session_root: Path) -> int | None:
    pf = _pid_file(session_root)
    if not pf.exists():
        return None
    try:
        data = json.loads(pf.read_text(encoding="utf-8"))
        return int(data.get("pid"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _kill_pid(pid: int) -> bool:
    try:
        # Kill process group if started with start_new_session
        os.killpg(pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        try:
            os.kill(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            return False
    return True


def stop_session(session: str | Path, *, reason: str = "stopped by user") -> dict[str, Any]:
    root = resolve_session_path(session)
    paths = SessionPaths(root=root)
    now = datetime.now().isoformat()
    killed = False
    pid = _read_pid(root)
    was_alive = is_running(root)

    if pid is not None:
        killed = _kill_pid(pid)
        try:
            # escalate if still alive
            if is_running(root):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (OSError, ProcessLookupError):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except (OSError, ProcessLookupError):
                        pass
                killed = True
        except Exception:  # noqa: BLE001
            pass

    state_path = paths.state / "session_state.yaml"
    state: dict[str, Any] = {}
    if state_path.exists():
        with state_path.open(encoding="utf-8") as f:
            state = yaml.safe_load(f) or {}
    state.update(
        {
            "status": "cancelled",
            "state": "Cancelled",
            "updated_at": now,
            "stop_reason": reason,
        }
    )
    with state_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(state, f, allow_unicode=True, sort_keys=False)

    reg_path = paths.state / "task_registry.yaml"
    if reg_path.exists():
        with reg_path.open(encoding="utf-8") as f:
            registry = yaml.safe_load(f) or {}
        tasks = list(registry.get("tasks") or [])
        for t in tasks:
            if str(t.get("status") or "").lower() == "running":
                t["status"] = "failed"
                t["error"] = reason
                t["updated_at"] = now
        registry["tasks"] = tasks
        with reg_path.open("w", encoding="utf-8") as f:
            yaml.safe_dump(registry, f, allow_unicode=True, sort_keys=False)

    pf = _pid_file(root)
    if pf.exists():
        try:
            pf.unlink()
        except OSError:
            pass

    return {
        "session_id": root.name,
        "path": str(root.resolve()),
        "status": "Cancelled",
        "killed": killed,
        "was_alive": was_alive,
        "pid": pid,
        "reason": reason,
    }
