"""Start / resume research sessions for MAC adapter (background capable)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from research_agent.mac.mapper import list_sessions, resolve_session_path
from research_agent.paths import PROJECT_ROOT, WORKSPACE_ROOT


def _pid_file(session_root: Path) -> Path:
    return session_root / "05_state" / "mac_runner.pid"


def _write_pid(session_root: Path, pid: int) -> None:
    path = _pid_file(session_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": pid}), encoding="utf-8")


def is_running(session: str | Path) -> bool:
    try:
        root = resolve_session_path(session)
    except FileNotFoundError:
        return False
    pf = _pid_file(root)
    if not pf.exists():
        return False
    try:
        data = json.loads(pf.read_text(encoding="utf-8"))
        pid = int(data.get("pid"))
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def _env_with_model(provider: str | None, model: str | None) -> dict[str, str]:
    env = {**os.environ}
    if not model:
        return env
    pname = provider or "local_qwen"
    if pname == "opencode":
        env["OPENCODE_MODEL"] = model
    else:
        env["LOCAL_LLM_MODEL"] = model
    return env


def start_session(
    goal: str,
    *,
    max_rounds: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    task_id: str | None = None,
    background: bool = True,
) -> dict[str, Any]:
    """Start a new session. When background=True, spawn detached CLI process."""
    env = _env_with_model(provider, model)
    if not background:
        # Apply model override for in-process load of providers.yaml
        prev: dict[str, str | None] = {}
        for key in ("LOCAL_LLM_MODEL", "OPENCODE_MODEL"):
            if key in env and env[key] != os.environ.get(key):
                prev[key] = os.environ.get(key)
                os.environ[key] = env[key]
        try:
            from research_agent.main_orchestrator import MainOrchestrator

            orch = MainOrchestrator(provider_name=provider, max_rounds=max_rounds)
            paths = asyncio.run(orch.run(goal, task_id=task_id))
            return {
                "session_id": paths.root.name,
                "path": str(paths.root.resolve()),
                "pid": None,
                "status": "Completed",
            }
        finally:
            for key, old in prev.items():
                if old is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = old

    cmd = ["uv", "run", "research-agent", "run", goal]
    if max_rounds is not None:
        cmd.extend(["--max-rounds", str(max_rounds)])
    if provider:
        cmd.extend(["--provider", provider])
    if task_id:
        cmd.extend(["--task-id", task_id])

    # Snapshot existing sessions to detect new one
    before = {s["id"] for s in list_sessions()}

    log_dir = WORKSPACE_ROOT / "_mac_runner_logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"start_{os.getpid()}.log"
    log_f = open(log_path, "a", encoding="utf-8")  # noqa: SIM115

    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        env=env,
    )

    # Wait briefly for session directory creation
    import time

    session_id = None
    session_path = None
    for _ in range(50):
        time.sleep(0.2)
        after = list_sessions()
        new_ones = [s for s in after if s["id"] not in before]
        if new_ones:
            session_id = new_ones[0]["id"]
            session_path = new_ones[0]["path"]
            break
        if proc.poll() is not None and not new_ones:
            break

    if session_path:
        _write_pid(Path(session_path), proc.pid)
        return {
            "session_id": session_id,
            "path": session_path,
            "pid": proc.pid,
            "status": "Running",
            "log": str(log_path),
        }

    # Fallback: process may still be starting
    return {
        "session_id": session_id or f"pending-{proc.pid}",
        "path": session_path or str(WORKSPACE_ROOT),
        "pid": proc.pid,
        "status": "Running",
        "log": str(log_path),
    }


def resume_session(
    session: str | Path,
    *,
    max_rounds: int | None = None,
    provider: str | None = None,
    background: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    root = resolve_session_path(session)
    if not background:
        from research_agent.main_orchestrator import MainOrchestrator

        orch = MainOrchestrator(provider_name=provider, max_rounds=max_rounds)
        try:
            paths = asyncio.run(orch.resume(root, force=force))
        except Exception as exc:  # noqa: BLE001
            return {
                "session_id": root.name,
                "path": str(root.resolve()),
                "pid": None,
                "status": "Failed",
                "error": str(exc),
            }
        state = orch.status(paths.root).get("state") or {}
        status = "Failed" if state.get("status") == "failed" else "Completed"
        return {
            "session_id": paths.root.name,
            "path": str(paths.root.resolve()),
            "pid": None,
            "status": status,
        }

    cmd = ["uv", "run", "research-agent", "resume", str(root)]
    if max_rounds is not None:
        cmd.extend(["--max-rounds", str(max_rounds)])
    if provider:
        cmd.extend(["--provider", provider])
    if force:
        cmd.append("--force")

    log_dir = WORKSPACE_ROOT / "_mac_runner_logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"resume_{root.name}.log"
    log_f = open(log_path, "a", encoding="utf-8")  # noqa: SIM115
    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _write_pid(root, proc.pid)
    return {
        "session_id": root.name,
        "path": str(root.resolve()),
        "pid": proc.pid,
        "status": "Running",
        "log": str(log_path),
    }
