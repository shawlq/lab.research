"""Agent-layer errors that must fail the session (not silent complete)."""

from __future__ import annotations


class StructuredOutputError(RuntimeError):
    """Model output could not be recovered as required structured artifacts."""
