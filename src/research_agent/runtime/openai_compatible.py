"""OpenAI-compatible model provider (local vLLM / etc.)."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from research_agent.runtime.base import ProviderResult


class OpenAICompatibleProvider:
    def __init__(
        self,
        name: str,
        *,
        endpoint: str,
        model: str,
        api_key_env: str = "LOCAL_LLM_API_KEY",
        timeout_seconds: int = 300,
        max_tokens: int = 8192,
    ) -> None:
        self.name = name
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self.api_key = os.environ.get(api_key_env, "EMPTY") or "EMPTY"
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
    ) -> ProviderResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.3 if temperature is None else temperature,
            "max_tokens": self.max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.endpoint}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        tool_calls_raw = message.get("tool_calls") or []
        tool_calls: list[dict[str, Any]] = []
        for tc in tool_calls_raw:
            fn = tc.get("function") or {}
            args = fn.get("arguments") or "{}"
            if isinstance(args, str):
                try:
                    args_obj = json.loads(args)
                except json.JSONDecodeError:
                    args_obj = {"raw": args}
            else:
                args_obj = args
            tool_calls.append(
                {
                    "id": tc.get("id"),
                    "name": fn.get("name"),
                    "arguments": args_obj,
                }
            )
        return ProviderResult(content=content, raw=data, tool_calls=tool_calls)
