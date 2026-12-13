"""Session-scoped file logging."""

from __future__ import annotations

import logging
from pathlib import Path


class SessionLogger:
    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = logs_dir
        logs_dir.mkdir(parents=True, exist_ok=True)
        self.workflow = self._make_logger("workflow", logs_dir / "workflow.log")
        self.agent = self._make_logger("agent_execution", logs_dir / "agent_execution.log")
        self.errors = self._make_logger("errors", logs_dir / "errors.log")

    @staticmethod
    def _make_logger(name: str, path: Path) -> logging.Logger:
        logger = logging.getLogger(f"research_agent.{name}.{path}")
        logger.setLevel(logging.INFO)
        logger.handlers.clear()
        logger.propagate = False
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        logger.addHandler(handler)
        # Also echo to console for UX
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(console)
        return logger
