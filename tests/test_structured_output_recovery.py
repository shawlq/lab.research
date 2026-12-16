"""Structured output recovery and fail-loud behavior."""

from pathlib import Path

import pytest
import yaml

from research_agent.agents.aa_agent import AAAgentExecutor
from research_agent.agents.base_agent import extract_json_block, extract_structured_dict
from research_agent.agents.ea_agent import EAAgentExecutor
from research_agent.agents.errors import StructuredOutputError
from research_agent.workflow.engine import WorkflowEngine
from research_agent.workflow.termination import decide_termination


def test_extract_json_block_skips_file_tree_fence():
    text = """
Done.

```
report/index.md
report/01_overview/overview.md
```

```yaml
research_complete: false
should_continue: true
status: continue
quality_score: 2
summary: continue research
next_tasks:
  - task_id: T1
    research_question: q
gaps: []
```
"""
    data = extract_json_block(text)
    assert isinstance(data, dict)
    assert data["should_continue"] is True
    assert data["research_complete"] is False


def test_extract_structured_dict_requires_keys():
    text = """
```yaml
foo: 1
```
```yaml
research_complete: false
should_continue: true
status: continue
next_tasks: []
```
"""
    data = extract_structured_dict(
        text, required_any_keys={"research_complete", "should_continue"}
    )
    assert data is not None
    assert data["should_continue"] is True


def test_aa_review_loads_merged_decision_yaml(tmp_path: Path):
    synth = tmp_path / "SYNTH"
    synth.mkdir()
    decision = {
        "research_complete": False,
        "should_continue": True,
        "status": "continue",
        "quality_score": 1.5,
        "summary": "from file",
        "gaps": [{"id": "G1", "description": "x"}],
        "next_tasks": [
            {
                "id": "RT3-01",
                "research_topic": "t",
                "research_question": "q",
                "keywords": ["NVIDIA DRIVE Thor"],
                "source_group": "mixed",
            }
        ],
    }
    (synth / "merged_decision.yaml").write_text(
        yaml.safe_dump(decision, allow_unicode=True), encoding="utf-8"
    )
    aa = AAAgentExecutor(runtime=None)  # type: ignore[arg-type]
    data = aa._resolve_review_decision(
        synth_dir=synth, synth_content="unstructured prose only", round_id=2
    )
    assert data["should_continue"] is True
    assert data["summary"] == "from file"


def test_aa_review_raises_when_unrecoverable(tmp_path: Path):
    synth = tmp_path / "SYNTH"
    synth.mkdir()
    aa = AAAgentExecutor(runtime=None)  # type: ignore[arg-type]
    with pytest.raises(StructuredOutputError):
        aa._resolve_review_decision(
            synth_dir=synth, synth_content="no yaml here", round_id=2
        )


def test_termination_respects_explicit_research_complete_false():
    d = decide_termination(
        current_round=2,
        max_rounds=5,
        review={
            "research_complete": False,
            "should_continue": False,
            "status": "complete",
            "next_tasks": [{"research_question": "more", "keywords": ["x"]}],
        },
        new_evidence_count=0,
        next_tasks=[{"research_question": "more", "keywords": ["x"]}],
        historical_tasks=[],
    )
    # Explicit research_complete=False → not treated as complete; has next tasks → continue
    assert d["continue"] is True


def test_false_complete_detection(tmp_path: Path):
    round_dir = tmp_path / "01_rounds" / "round_02"
    round_dir.mkdir(parents=True)
    (round_dir / "round_decision.yaml").write_text(
        yaml.safe_dump(
            {
                "continue": False,
                "reason": "research_complete",
                "detail": "AA marked research complete",
                "review_summary": "Fallback review due to unstructured model output",
            }
        ),
        encoding="utf-8",
    )

    class _P:
        def round_dir(self, n: int) -> Path:
            return tmp_path / "01_rounds" / f"round_{n:02d}"

        def final_report(self) -> Path:
            return tmp_path / "03_reports" / "final"

    assert WorkflowEngine._looks_like_false_complete(
        _P(), current_round=2, max_rounds=5  # type: ignore[arg-type]
    )


def test_ea_resolve_report_from_workdir(tmp_path: Path):
    work = tmp_path / "EA-1"
    report = work / "report"
    report.mkdir(parents=True)
    (report / "index.md").write_text(
        "# Real Report\n\n## Overview\n\nSubstantial overview content about vehicle SoC deployment.\n",
        encoding="utf-8",
    )
    overview = report / "01_overview"
    overview.mkdir()
    (overview / "overview.md").write_text(
        "## Overview\n\nSubstantial overview content about vehicle SoC deployment and Thor U.\n",
        encoding="utf-8",
    )
    ea = EAAgentExecutor(runtime=None)  # type: ignore[arg-type]
    data = ea._resolve_report_payload(
        work_dir=work,
        content="```\nreport/index.md\n```\n",
        round_id=2,
    )
    assert "Substantial overview" in data["index_md"]
