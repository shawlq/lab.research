"""OpenCode CLI provider adapter."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from research_agent.runtime.base import ProviderResult


class OpenCodeCLIProvider:
    def __init__(
        self,
        name: str,
        *,
        binary: str = "opencode",
        model: str = "deepseek",
        timeout_seconds: int = 600,
    ) -> None:
        self.name = name
        self.binary = binary or os.environ.get(
            "OPENCODE_BIN", "/home/atom/.opencode/bin/opencode"
        )
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        work_dir: Path | None = None,
    ) -> ProviderResult:
        # Flatten messages into a single prompt for CLI non-interactive run.
        parts: list[str] = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            parts.append(f"[{role.upper()}]\n{content}")
        if tools:
            parts.append(
                "[TOOLS AVAILABLE]\n"
                + "\n".join(t.get("function", {}).get("name", "") for t in tools)
                + "\nPrefer writing required output files directly in the work directory."
            )
        prompt = "\n\n".join(parts)

        cmd = [
            self.binary,
            "run",
            "--auto",
            "-p",
            prompt,
        ]
        cwd = str(work_dir) if work_dir else None
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "OPENCODE_MODEL": self.model},
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout_seconds
            )
        except asyncio.TimeoutError:
            proc.kill()
            raise TimeoutError(f"OpenCode timed out after {self.timeout_seconds}s")

        out = stdout.decode("utf-8", errors="replace")
        err = stderr.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(
                f"OpenCode failed (code={proc.returncode}): {err or out}"
            )
        return ProviderResult(
            content=out.strip(),
            raw={"stdout": out, "stderr": err, "returncode": proc.returncode},
            tool_calls=[],
        )
