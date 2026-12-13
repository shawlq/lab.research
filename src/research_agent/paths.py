"""Project path helpers."""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent.parent
AGENTS_DIR = PROJECT_ROOT / "agents"
COMMON_DIR = PROJECT_ROOT / "common"
WORKFLOW_DIR = PROJECT_ROOT / "workflow"
WORKSPACE_ROOT = PROJECT_ROOT / ".workspace"
