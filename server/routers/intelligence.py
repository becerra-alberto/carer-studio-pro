"""Intelligence provider endpoints — status, provider catalog."""

from __future__ import annotations

from fastapi import APIRouter

from server.models import (
    IntelligenceProviderInfo,
    IntelligenceStageStatus,
)

router = APIRouter(tags=["intelligence"])

_INTELLIGENCE_PROVIDER_CATALOG: list[dict[str, str]] = [
    {
        "provider_type": "claude_subprocess",
        "description": "Runs 'claude -p' as a local subprocess. Requires the Claude CLI on PATH.",
    },
]


@router.get("/intelligence/status", response_model=list[IntelligenceStageStatus])
async def intelligence_status() -> list[IntelligenceStageStatus]:
    """Return live health check results for all intelligence stages."""
    import time

    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry

    registry = get_registry()
    results: list[IntelligenceStageStatus] = []

    for stage in IntelligenceStage:
        provider_type, model = registry._stage_config(stage.value)
        provider = registry._get_or_create(provider_type, model)

        t0 = time.perf_counter()
        try:
            healthy = provider.health_check()
            latency_ms: float | None = (time.perf_counter() - t0) * 1000
        except Exception:
            healthy = False
            latency_ms = None

        results.append(
            IntelligenceStageStatus(
                stage=stage.value,
                provider_name=provider.provider_name,
                model_id=model,
                healthy=healthy,
                latency_ms=latency_ms,
            )
        )

    return results


@router.get("/intelligence/providers", response_model=list[IntelligenceProviderInfo])
async def intelligence_providers() -> list[IntelligenceProviderInfo]:
    """Return available intelligence provider types and their descriptions."""
    return [
        IntelligenceProviderInfo(
            provider_type=entry["provider_type"],
            description=entry["description"],
        )
        for entry in _INTELLIGENCE_PROVIDER_CATALOG
    ]
