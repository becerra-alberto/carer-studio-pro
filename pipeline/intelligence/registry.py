"""ProviderRegistry — routes pipeline stages to configured IntelligenceProviders.

Each pipeline stage (scoring, enrichment, etc.) can use its own provider and
model. Configuration is read from env vars via pipeline.config.Settings. The
registry is a singleton; call get_registry() to obtain the shared instance.

Design decisions:
- Singleton per process, lazily created by get_registry().
- Instance caching: identical (type, model) pairs share one provider object.
- Health check on first access: falls back to default on failure.
- Unknown provider types raise ValueError immediately.
- Invalid stage names raise ValueError immediately.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from pipeline.intelligence.config import VALID_STAGES, env_var_names
from pipeline.intelligence.protocol import IntelligenceProvider

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Default provider configuration — used when no env vars are set and as fallback.
_DEFAULT_PROVIDER_TYPE = "claude_subprocess"
_DEFAULT_MODEL = "haiku"

# Supported provider types (including test-only mock).
_AVAILABLE_PROVIDERS: tuple[str, ...] = ("claude_subprocess", "mock")


class ProviderRegistry:
    """Maps intelligence stages to configured, cached provider instances.

    Do not instantiate directly — use :func:`get_registry` for the
    process-wide singleton.
    """

    def __init__(self) -> None:
        # Cache: (provider_type, model) -> provider instance
        self._cache: dict[tuple[str, str], IntelligenceProvider] = {}
        # Tracks which stages have completed their first-access health check.
        self._health_checked: set[str] = set()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_provider(self, stage: str) -> IntelligenceProvider:
        """Return the configured provider for *stage*.

        On first access for a stage the provider's ``health_check()`` is run.
        A failing check logs a warning and returns the default provider instead.
        If the default provider also fails, ``RuntimeError`` is raised.

        Args:
            stage: Stage name string, e.g. ``"scoring"``.

        Returns:
            An :class:`IntelligenceProvider` instance.

        Raises:
            ValueError: If *stage* is not a recognised stage name.
            ValueError: If the configured provider type is unknown.
            RuntimeError: If both the configured provider and the default
                fail their health checks on first access.
        """
        if stage not in VALID_STAGES:
            raise ValueError(
                f"Unknown intelligence stage: {stage!r}. "
                f"Valid stages: {sorted(VALID_STAGES)}"
            )

        provider_type, model = self._stage_config(stage)
        provider = self._get_or_create(provider_type, model)

        if stage not in self._health_checked:
            self._health_checked.add(stage)
            if not provider.health_check():
                logger.warning(
                    "Health check failed for provider %r/%r (stage=%r); "
                    "falling back to default %r/%r.",
                    provider_type,
                    model,
                    stage,
                    _DEFAULT_PROVIDER_TYPE,
                    _DEFAULT_MODEL,
                )
                default_provider = self._get_or_create(
                    _DEFAULT_PROVIDER_TYPE, _DEFAULT_MODEL
                )
                if not default_provider.health_check():
                    raise RuntimeError(
                        f"Default provider {_DEFAULT_PROVIDER_TYPE!r}/{_DEFAULT_MODEL!r} "
                        f"also failed health check. Cannot serve stage {stage!r}."
                    )
                return default_provider

        return provider

    def list_providers(self) -> dict[str, str]:
        """Return a mapping of each stage name to ``"{provider_type}/{model}"``.

        Returns:
            Dict with one entry per valid stage, regardless of whether the
            provider has been accessed yet.
        """
        result: dict[str, str] = {}
        for stage in VALID_STAGES:
            provider_type, model = self._stage_config(stage)
            result[stage] = f"{provider_type}/{model}"
        return result

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _stage_config(self, stage: str) -> tuple[str, str]:
        """Read env vars for *stage* and return (provider_type, model)."""
        # Test mode: route all stages through the mock provider.
        if os.environ.get("CAREER_TEST_MODE", "") == "1":
            return "mock", "mock"
        provider_env, model_env = env_var_names(stage)
        provider_type = os.environ.get(provider_env, _DEFAULT_PROVIDER_TYPE)
        model = os.environ.get(model_env, _DEFAULT_MODEL)
        return provider_type, model

    def _get_or_create(self, provider_type: str, model: str) -> IntelligenceProvider:
        """Return a cached provider instance, creating one if needed.

        Args:
            provider_type: Provider identifier string.
            model: Model identifier string.

        Returns:
            An :class:`IntelligenceProvider` instance.

        Raises:
            ValueError: If *provider_type* is not in ``_AVAILABLE_PROVIDERS``.
        """
        key = (provider_type, model)
        if key not in self._cache:
            self._cache[key] = self._create_provider(provider_type, model)
        return self._cache[key]

    def _create_provider(self, provider_type: str, model: str) -> IntelligenceProvider:
        """Instantiate and return a provider of the given type.

        Args:
            provider_type: Must be one of ``_AVAILABLE_PROVIDERS``.
            model: Model identifier to pass to the provider constructor.

        Returns:
            A new :class:`IntelligenceProvider` instance.

        Raises:
            ValueError: If *provider_type* is unrecognised.
        """
        if provider_type == "claude_subprocess":
            from pipeline.intelligence.claude_subprocess import ClaudeSubprocessProvider
            return ClaudeSubprocessProvider(model=model)

        if provider_type == "mock":
            from pipeline.intelligence.mock_provider import MockIntelligenceProvider
            return MockIntelligenceProvider()

        raise ValueError(
            f"Unknown provider type: {provider_type!r}. "
            f"Available providers: {list(_AVAILABLE_PROVIDERS)}"
        )


# Module-level singleton.
_registry: ProviderRegistry | None = None


def get_registry() -> ProviderRegistry:
    """Return the process-wide :class:`ProviderRegistry` singleton.

    Creates it on first call; subsequent calls return the cached instance.
    """
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
    return _registry
