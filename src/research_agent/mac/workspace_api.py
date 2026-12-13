"""Workspace tree / file helpers for MAC protocol."""

from __future__ import annotations

import mimetypes
from datetime import datetime
from pathlib import Path
from typing import Any

from research_agent.mac.mapper import resolve_session_path

TEXT_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".css",
    ".html",
    ".xml",
    ".toml",
    ".ini",
    ".cfg",
    ".log",
    ".csv",
    ".sh",
}


def _rel(root: Path, path: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def _safe_join(root: Path, rel: str) -> Path:
    target = (root / rel).resolve()
    if not str(target).startswith(str(root.resolve())):
        raise ValueError("Path escapes workspace root")
    return target


def build_tree(session: str | Path, *, max_depth: int = 8) -> dict[str, Any]:
    root = resolve_session_path(session)

    def walk(path: Path, depth: int) -> dict[str, Any]:
        rel = "." if path == root else _rel(root, path)
        node: dict[str, Any] = {
            "name": path.name if path != root else root.name,
            "path": rel,
            "type": "directory" if path.is_dir() else "file",
        }
        try:
            st = path.stat()
            node["modified_at"] = datetime.fromtimestamp(st.st_mtime).isoformat()
            if path.is_file():
                node["size"] = st.st_size
        except OSError:
            pass
        if path.is_dir() and depth < max_depth:
            children: list[dict[str, Any]] = []
            try:
                entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                entries = []
            for child in entries:
                if child.name.startswith(".") and child.name not in {".workspace"}:
                    # keep normal hidden? skip __pycache__ etc
                    if child.name in {"__pycache__", ".git"}:
                        continue
                children.append(walk(child, depth + 1))
            node["children"] = children
        return node

    return walk(root, 0)


def read_file(session: str | Path, rel_path: str, *, max_bytes: int = 512_000) -> dict[str, Any]:
    root = resolve_session_path(session)
    path = _safe_join(root, rel_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"File not found: {rel_path}")
    st = path.stat()
    mime, _ = mimetypes.guess_type(str(path))
    is_text = path.suffix.lower() in TEXT_EXTENSIONS or (mime or "").startswith("text/")
    meta: dict[str, Any] = {
        "path": _rel(root, path),
        "name": path.name,
        "size": st.st_size,
        "mime": mime,
        "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(),
        "binary": not is_text,
    }
    if is_text and st.st_size <= max_bytes:
        meta["encoding"] = "utf-8"
        meta["text"] = path.read_text(encoding="utf-8", errors="replace")
    elif is_text:
        meta["encoding"] = "utf-8"
        meta["text"] = path.read_text(encoding="utf-8", errors="replace")[:max_bytes]
        meta["truncated"] = True
    return meta


def file_bytes(session: str | Path, rel_path: str) -> tuple[Path, bytes]:
    root = resolve_session_path(session)
    path = _safe_join(root, rel_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"File not found: {rel_path}")
    return path, path.read_bytes()
