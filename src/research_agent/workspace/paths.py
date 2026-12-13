"""Session path layout."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SessionPaths:
    root: Path

    @property
    def session(self) -> Path:
        return self.root / "00_session"

    @property
    def rounds(self) -> Path:
        return self.root / "01_rounds"

    @property
    def knowledge(self) -> Path:
        return self.root / "02_knowledge"

    @property
    def evidence(self) -> Path:
        return self.knowledge / "evidence"

    @property
    def conclusions(self) -> Path:
        return self.knowledge / "conclusions"

    @property
    def open_questions(self) -> Path:
        return self.knowledge / "open_questions"

    @property
    def reports(self) -> Path:
        return self.root / "03_reports"

    @property
    def logs(self) -> Path:
        return self.root / "04_logs"

    @property
    def state(self) -> Path:
        return self.root / "05_state"

    def round_dir(self, round_id: int) -> Path:
        return self.rounds / f"round_{round_id:02d}"

    def role_dir(self, round_id: int, role: str) -> Path:
        return self.round_dir(round_id) / role

    def role_inputs(self, round_id: int, role: str) -> Path:
        return self.role_dir(round_id, role) / "inputs"

    def role_outputs(self, round_id: int, role: str) -> Path:
        return self.role_dir(round_id, role) / "outputs"

    def agent_outputs(self, round_id: int, role: str, agent_id: str) -> Path:
        return self.role_outputs(round_id, role) / agent_id

    def report_version(self, version: int) -> Path:
        return self.reports / f"v{version}"

    def final_report(self) -> Path:
        return self.reports / "final"
