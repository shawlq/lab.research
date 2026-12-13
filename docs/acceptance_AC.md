# Acceptance Checklist (AC-01 ~ AC-16)

Session used: `.workspace/task_qnx_research_20261213_115215`

| ID | Item | Result | Evidence |
|---|---|---|---|
| AC-01 | Task creation | PASS | Independent session dir created |
| AC-02 | Research Brief | PASS | `00_session/research_brief.md` |
| AC-03 | AA team | PASS | Round AA-1/AA-2 + SYNTH outputs |
| AC-04 | SA dynamic team | PASS | SA-1/SA-2/SA-3 created from source groups |
| AC-05 | Multi-channel search | PASS | official_docs / academic / video groups routed |
| AC-06 | Evidence Card | PASS | `02_knowledge/evidence/E*.yaml` (12 cards, real URLs) |
| AC-07 | EA report | PASS | chapterized `report/index.md` |
| AC-08 | AA review | PASS | `review_result.md` + gaps |
| AC-09 | Incremental research | PASS | Round 2 used `next_round_tasks` |
| AC-10 | Knowledge reuse | PASS | Shared `02_knowledge/evidence` + URL/title dedup |
| AC-11 | Round control | PASS | Stopped at max_rounds=2 |
| AC-12 | Traceability | PASS | per-round inputs/outputs + `04_logs` + task_registry |
| AC-13 | Report versions | PASS | `03_reports/v1`, `v2`, `final` |
| AC-14 | Model switch | PASS | providers.yaml: `local_qwen` + `opencode`; CLI `--provider` |
| AC-15 | Task resume | PASS | `research-agent resume <session>` + task_registry retry |
| AC-16 | Final summary | PASS | `00_session/session_summary.md` |

Notes:

- Without `TAVILY_API_KEY`, web search falls back to arXiv / Semantic Scholar / Crossref / Wikipedia / official doc portals / DuckDuckGo.
- OpenCode path is implemented via CLI adapter; acceptance run used `local_qwen`.
