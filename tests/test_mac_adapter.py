"""MAC adapter contract smoke tests."""

from __future__ import annotations

from pathlib import Path

from research_agent.mac.events import list_events
from research_agent.mac.mapper import build_snapshot, list_sessions
from research_agent.mac.workspace_api import build_tree, read_file
from research_agent.paths import PROJECT_ROOT, WORKSPACE_ROOT


def test_mac_yaml_exists():
    assert (PROJECT_ROOT / "mac.yaml").exists()


def test_list_sessions_and_snapshot():
    sessions = list_sessions()
    assert isinstance(sessions, list)
    completed = [s for s in sessions if s["status"] == "Completed"]
    if not completed:
        # allow empty CI without workspace fixtures
        assert WORKSPACE_ROOT.exists()
        return
    sid = completed[0]["id"]
    snap = build_snapshot(sid)
    assert snap["id"] == sid
    assert snap["type"] == "Research"
    assert snap["main_agent"]["id"] == "MAIN"
    assert isinstance(snap["teams"], list)
    assert isinstance(snap["tasks"], list)
    events = list_events(sid)
    assert isinstance(events, list)
    assert len(events) >= 1
    tree = build_tree(sid, max_depth=2)
    assert tree["type"] == "directory"
    meta = read_file(sid, "05_state/session_state.yaml")
    assert meta["name"] == "session_state.yaml"
    assert meta.get("text")


def test_resolve_by_path():
    sessions = list(WORKSPACE_ROOT.glob("task_*")) if WORKSPACE_ROOT.exists() else []
    if not sessions:
        return
    path = sessions[0]
    snap = build_snapshot(path)
    assert Path(snap["workspace_root"]).name == path.name
