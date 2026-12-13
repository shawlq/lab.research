# Agent Research Workflow

Multi-Agent autonomous research system (Main / AA / SA / EA) with deterministic workflow control, dual model providers, and file-based artifact handoff.

## Quick start

```bash
cd research-agent
cp .env.example .env   # fill TAVILY_API_KEY if available
uv sync
uv run research-agent run "你的研究目标" --max-rounds 2 --provider local_qwen
uv run research-agent status .workspace/task_...
uv run research-agent resume .workspace/task_...
```

## Providers

- `local_qwen`: OpenAI-compatible endpoint (default `http://localhost:8000/v1`)
- `opencode`: OpenCode CLI (`opencode run`)

Configure in `common/config/providers.yaml`. Secrets via environment variables only.

## Search

- Tavily / Brave (API keys)
- DuckDuckGo HTML fallback (no key)
- arXiv API
- Video metadata (YouTube API optional + site-restricted web search)

## Layout

See SRS / design: `agents/`, `common/`, `workflow/`, `src/research_agent/`, `.workspace/`.

## MAC monitoring adapter

```bash
uv run research-agent mac info
uv run research-agent mac sessions
uv run research-agent mac snapshot <session_id>
```

Manifest: `mac.yaml` (consumed by Multi-Agent Cluster Console).
