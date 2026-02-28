"""MockIntelligenceProvider — test-only provider returning pre-canned JSON.

Used when CAREER_TEST_MODE=1 is set in the server subprocess environment.
Returns a superset JSON response that satisfies all Phase 4.5 prompt schemas
without making any real subprocess or API calls.

IMPORTANT: Never import this module unconditionally in production code paths.
The registry checks CAREER_TEST_MODE before loading this module.
"""

from __future__ import annotations

import json

from pipeline.intelligence.protocol import InvocationResult

# A single JSON response satisfying all Phase 4.5 prompt schemas simultaneously:
# - Enricher schema: requires enriched_text (non-empty)
# - Reviewer schema: requires verdict in ('passed', 'flagged')
# - Scorer schema: requires 5 dimensions in [1.0, 5.0], gap_labels, rationale
_MOCK_RESPONSE: str = json.dumps(
    {
        # Enricher fields
        "enriched_text": "Delivered measurable impact through this initiative.",
        "transformations_applied": ["quantified_impact"],
        "support_flags": [],
        "metric_placeholders": [],
        # Reviewer fields
        "verdict": "passed",
        "reasons": [],
        # Scorer fields
        "technical_depth": 3.0,
        "commercial_relevance": 3.0,
        "seniority_signal": 3.0,
        "evidence_quality": 3.0,
        "clarity": 3.0,
        "gap_labels": [],
        "rationale": {
            "technical_depth": "Adequate technical detail.",
            "commercial_relevance": "Relevant to business context.",
            "seniority_signal": "Shows appropriate level.",
            "evidence_quality": "Good evidence provided.",
            "clarity": "Clear and concise.",
        },
    }
)


class MockIntelligenceProvider:
    """Test-only intelligence provider that never calls external processes.

    Returns pre-canned JSON for every invoke() call, satisfying all
    Phase 4.5 prompt schemas (enricher, reviewer, scorer).
    """

    _provider_name: str = "mock"

    def __init__(self) -> None:
        self._model = "mock"

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def model(self) -> str:
        return self._model

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        """Return pre-canned JSON satisfying all Phase 4.5 schemas."""
        return _MOCK_RESPONSE

    def health_check(self) -> bool:
        """Always healthy — no external dependency."""
        return True

    def last_invocation_result(self) -> InvocationResult | None:
        """No result tracking for mock provider."""
        return None
