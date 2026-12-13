from research_agent.workspace.manager import WorkspaceManager


def test_create_session(tmp_path):
    wm = WorkspaceManager(workspace_root=tmp_path)
    paths = wm.create_session("QNX migration research", task_id="qnx_research")
    assert paths.session.exists()
    assert (paths.session / "original_request.md").exists()
    state = wm.read_state(paths)
    assert state["state"] == "SessionInit"
    wm.prepare_round(paths, 1)
    assert paths.role_outputs(1, "sa").exists()
