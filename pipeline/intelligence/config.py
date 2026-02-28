"""Intelligence-specific config helpers — stage-to-env-var mapping.

Maps each IntelligenceStage to its provider and model env var names.
The ProviderRegistry reads these to determine which provider/model to
instantiate for each pipeline stage.
"""

from __future__ import annotations

from pipeline.intelligence.protocol import IntelligenceStage

# All recognised pipeline stages. Determines valid stage names for the registry.
VALID_STAGES: tuple[str, ...] = tuple(stage.value for stage in IntelligenceStage)

# Mapping from stage name → (provider_env_var, model_env_var)
_STAGE_ENV_MAP: dict[str, tuple[str, str]] = {
    IntelligenceStage.SCORING: (
        "CAREER_SCORING_PROVIDER",
        "CAREER_SCORING_MODEL",
    ),
    IntelligenceStage.ENRICHMENT: (
        "CAREER_ENRICHMENT_PROVIDER",
        "CAREER_ENRICHMENT_MODEL",
    ),
    IntelligenceStage.ADVERSARIAL_REVIEW: (
        "CAREER_ADVERSARIAL_REVIEW_PROVIDER",
        "CAREER_ADVERSARIAL_REVIEW_MODEL",
    ),
    IntelligenceStage.COMPOSITION: (
        "CAREER_COMPOSITION_PROVIDER",
        "CAREER_COMPOSITION_MODEL",
    ),
    IntelligenceStage.QUALITY_GATE: (
        "CAREER_QUALITY_GATE_PROVIDER",
        "CAREER_QUALITY_GATE_MODEL",
    ),
}


def env_var_names(stage: str) -> tuple[str, str]:
    """Return (provider_env_var, model_env_var) for the given stage name.

    Args:
        stage: Stage name string (e.g., ``"scoring"``).

    Returns:
        Tuple of two env var names.

    Raises:
        ValueError: If the stage is not recognised.
    """
    if stage not in _STAGE_ENV_MAP:
        raise ValueError(
            f"Unknown intelligence stage: {stage!r}. "
            f"Valid stages: {sorted(_STAGE_ENV_MAP)}"
        )
    return _STAGE_ENV_MAP[stage]
