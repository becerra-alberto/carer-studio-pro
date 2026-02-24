"""IntelligenceProvider protocol, InvocationResult dataclass, and IntelligenceStage enum.

Defines the foundational abstractions for the modular intelligence provider layer
introduced in Phase 4.5. Consuming code depends only on this protocol — providers
are interchangeable without modifying callers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable


@runtime_checkable
class IntelligenceProvider(Protocol):
    """Structural protocol for all LLM-backed intelligence providers.

    Any class with matching method signatures satisfies this protocol without
    explicit inheritance. Use @runtime_checkable to allow isinstance() checks.
    """

    @property
    def provider_name(self) -> str:
        """Unique identifier for this provider (e.g., 'claude_cli', 'openai')."""
        ...

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        """Execute a prompt and return the raw response text.

        Args:
            prompt: The full prompt string to send to the provider.
            output_schema: Optional JSON schema hint. The provider MAY use this
                to request structured output but is not required to enforce it.

        Returns:
            Raw response string. Caller is responsible for JSON parsing and
            schema validation.
        """
        ...

    def health_check(self) -> bool:
        """Return True if the provider is reachable and operational."""
        ...


@dataclass(frozen=True)
class InvocationResult:
    """Metadata captured from a single provider invocation for observability.

    Frozen to prevent accidental mutation after construction.
    """

    response_text: str
    latency_ms: float
    token_count: int | None
    provider_name: str
    model_id: str


class IntelligenceStage(StrEnum):
    """Pipeline stages that consume intelligence providers.

    Used as routing keys in the provider registry (Story 1.3).
    Values match member names for straightforward serialization.
    """

    SCORING = "scoring"
    ENRICHMENT = "enrichment"
    ADVERSARIAL_REVIEW = "adversarial_review"
    COMPOSITION = "composition"
    QUALITY_GATE = "quality_gate"
