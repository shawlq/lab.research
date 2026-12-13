"""Artifact registry for a research session."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.config import ensure_dir


class ArtifactRegistry:
    def __init__(self, path: Path) -> None:
        self.path = path
        ensure_dir(path.parent)
        if not path.exists():
            self._write({"artifacts": []})

    def _read(self) -> dict[str, Any]:
        with self.path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {"artifacts": []}

    def _write(self, data: dict[str, Any]) -> None:
        with self.path.open("w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)

    def register(self, meta: dict[str, Any]) -> None:
        data = self._read()
        meta = {**meta, "registered_at": datetime.now().isoformat()}
        data.setdefault("artifacts", []).append(meta)
        self._write(data)

    def list(self, *, artifact_type: str | None = None) -> list[dict[str, Any]]:
        items = self._read().get("artifacts", [])
        if artifact_type:
            return [a for a in items if a.get("artifact_type") == artifact_type]
        return items
