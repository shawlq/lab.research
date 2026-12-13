import pytest

from research_agent.artifacts.contracts import ArtifactValidator


def test_evidence_card_accepts_allowlisted_url():
    v = ArtifactValidator(allowed_urls={"https://example.com/a"})
    card = v.validate_evidence_card(
        {
            "evidence_id": "E001",
            "title": "t",
            "source": {
                "name": "ex",
                "type": "technical_blog",
                "url": "https://example.com/a",
            },
            "research_topic": "x",
            "key_findings": ["a"],
            "evidence_quality": "high",
            "source_excerpt": "snip",
        }
    )
    assert card.evidence_id == "E001"


def test_evidence_card_rejects_unknown_url():
    v = ArtifactValidator(allowed_urls={"https://example.com/a"})
    with pytest.raises(ValueError):
        v.validate_evidence_card(
            {
                "evidence_id": "E001",
                "title": "t",
                "source": {
                    "name": "ex",
                    "type": "technical_blog",
                    "url": "https://evil.example/fake",
                },
                "research_topic": "x",
                "key_findings": ["a"],
                "evidence_quality": "high",
                "source_excerpt": "snip",
            }
        )


def test_termination_max_rounds():
    from research_agent.workflow.termination import decide_termination

    d = decide_termination(
        current_round=5,
        max_rounds=5,
        review={"should_continue": True},
        new_evidence_count=10,
        next_tasks=[{"research_question": "more"}],
        historical_tasks=[],
    )
    assert d["continue"] is False
    assert d["reason"] == "max_rounds"
