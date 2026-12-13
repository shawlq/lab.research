"""Artifact schemas and validation."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator


ALLOWED_SOURCE_TYPES = {
    "official_document",
    "official_forum",
    "engineering_practice",
    "academic_paper",
    "technical_blog",
    "video",
    "community_discussion",
    "other",
}


class EvidenceSource(BaseModel):
    name: str
    type: str
    url: str
    published_at: str | None = None
    accessed_at: str | None = None

    @field_validator("type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        if v not in ALLOWED_SOURCE_TYPES:
            raise ValueError(f"unsupported source type: {v}")
        return v


class EvidenceCard(BaseModel):
    evidence_id: str
    title: str
    source: EvidenceSource
    research_topic: str
    key_findings: list[str] = Field(default_factory=list)
    technical_details: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_quality: str = "medium"
    cross_validation: dict[str, Any] = Field(
        default_factory=lambda: {"status": "pending", "related_evidence": []}
    )
    source_excerpt: str = ""
    related_questions: list[str] = Field(default_factory=list)

    @field_validator("evidence_quality")
    @classmethod
    def validate_quality(cls, v: str) -> str:
        if v not in {"high", "medium", "low"}:
            raise ValueError("evidence_quality must be high|medium|low")
        return v


class ArtifactMeta(BaseModel):
    task_id: str
    round_id: int
    agent_id: str
    artifact_type: str
    created_at: str
    related_inputs: list[str] = Field(default_factory=list)
    path: str
    status: str = "ok"


class ArtifactValidator:
    def __init__(self, allowed_urls: set[str] | None = None) -> None:
        self.allowed_urls = allowed_urls or set()

    def set_allowed_urls(self, urls: set[str]) -> None:
        self.allowed_urls = {u.rstrip("/") for u in urls if u}

    def validate_evidence_card(
        self, data: dict[str, Any], *, enforce_url_allowlist: bool = True
    ) -> EvidenceCard:
        card = EvidenceCard.model_validate(data)
        if enforce_url_allowlist and self.allowed_urls:
            url = card.source.url.rstrip("/")
            normalized = {u.rstrip("/") for u in self.allowed_urls}
            if url not in normalized and card.source.url not in self.allowed_urls:
                raise ValueError(
                    f"Evidence URL not from search providers: {card.source.url}"
                )
        return card

    def validate_evidence_file(
        self, path: Path, *, enforce_url_allowlist: bool = True
    ) -> EvidenceCard:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return self.validate_evidence_card(
            data, enforce_url_allowlist=enforce_url_allowlist
        )

    @staticmethod
    def require_files(directory: Path, names: list[str]) -> list[str]:
        missing = [n for n in names if not (directory / n).exists()]
        return missing

    @staticmethod
    def make_meta(
        *,
        task_id: str,
        round_id: int,
        agent_id: str,
        artifact_type: str,
        path: Path | str,
        related_inputs: list[str] | None = None,
        status: str = "ok",
    ) -> dict[str, Any]:
        return ArtifactMeta(
            task_id=task_id,
            round_id=round_id,
            agent_id=agent_id,
            artifact_type=artifact_type,
            created_at=datetime.now().isoformat(),
            related_inputs=related_inputs or [],
            path=str(path),
            status=status,
        ).model_dump()
