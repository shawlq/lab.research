"""OpenCode CLI provider adapter."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

from research_agent.runtime.base import ProviderResult

# Short aliases → OpenCode v2 `provider/model` ids.
_MODEL_ALIASES: dict[str, str] = {
    "deepseek": "opencode/deepseek-v4.1-flash-free",
    "deepseek-v4.1-flash-free": "opencode/deepseek-v4.1-flash-free",
}


class OpenCodeCLIProvider:
    def __init__(
        self,
        name: str,
        *,
        binary: str = "opencode",
        model: str = "opencode/deepseek-v4.1-flash-free",
        timeout_seconds: int = 600,
    ) -> None:
        self.name = name
        self.binary = binary or os.environ.get(
            "OPENCODE_BIN", "/home/atom/.opencode/bin/opencode"
        )
        self.model = model
        self.timeout_seconds = timeout_seconds

    def _resolve_model(self) -> str | None:
        raw = (self.model or "").strip()
        if not raw:
            return None
        if "/" in raw:
            return raw
        aliased = _MODEL_ALIASES.get(raw) or _MODEL_ALIASES.get(raw.lower())
        if aliased:
            return aliased
        # Bare ids usually live under the opencode provider namespace.
        return f"opencode/{raw}"

    @staticmethod
    def _extract_text(stdout: str) -> str:
        """Parse `--format json` NDJSON; fall back to stripped plain text."""
        texts: list[str] = []
        saw_json = False
        for line in stdout.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            saw_json = True
            if event.get("type") != "text":
                continue
            part = event.get("part") or {}
            text = part.get("text")
            if isinstance(text, str) and text:
                texts.append(text)
        if saw_json:
            return "\n".join(texts).strip()
        # Non-JSON / legacy: drop ANSI + banner lines like "> build · model"
        plain = re.sub(r"\x1b\[[0-9;]*m", "", stdout)
        lines = [
            ln
            for ln in plain.splitlines()
            if ln.strip() and not ln.strip().startswith("> ")
        ]
        return "\n".join(lines).strip()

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

        # OpenCode v2+: message is positional; model via -m provider/model.
        cmd = [
            self.binary,
            "run",
            "--auto",
            "--archived",
            "--format",
            "json",
        ]
        model = self._resolve_model()
        if model:
            cmd.extend(["-m", model])
        cmd.append(prompt)

        cwd = str(work_dir) if work_dir else None
        env = {**os.environ}
        if model:
            env["OPENCODE_MODEL"] = model
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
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
        content = self._extract_text(out)
        return ProviderResult(
            content=content,
            raw={
                "stdout": out,
                "stderr": err,
                "returncode": proc.returncode,
                "model": model,
            },
            tool_calls=[],
        )
