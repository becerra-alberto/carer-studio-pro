"""Pydantic response models for intelligence provider status and stage config.

Used by API and CLI endpoints to report provider health and routing configuration.
"""

from __future__ import annotations

from pydantic import BaseModel


class ProviderStatusResponse(BaseModel):
    """Health and identity information for a single intelligence provider."""

    provider_name: str
    model_id: str
    healthy: bool
    latency_ms: float | None


class StageConfigResponse(BaseModel):
    """Active provider routing configuration for a single pipeline stage."""

    stage: str
    provider_name: str
    model_id: str
