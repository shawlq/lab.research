# Artifact Contracts

All handoff artifacts must include metadata:

- task_id
- round_id
- agent_id
- artifact_type
- created_at
- related_inputs
- path
- status

## Required by stage

| Stage | Required outputs |
|---|---|
| Brief | research_brief.md |
| AA planning | search_tasks.yaml, analysis_report.md |
| SA | evidence_index.yaml, evidence/*.yaml, search_summary.md, source_list.md, unresolved_questions.md |
| EA | report/index.md, conclusion_evidence_mapping.yaml, gap_candidates.yaml, report_version.yaml |
| AA review | review_result.md, research_gaps.yaml, next_round_tasks.yaml, analysis_report.md |
| Final | session_summary.md |
