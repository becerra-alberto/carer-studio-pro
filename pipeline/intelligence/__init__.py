"""Intelligence provider package — public API.

Import from here rather than reaching into submodules:

    from pipeline.intelligence import IntelligenceProvider, InvocationResult, IntelligenceStage
"""

from pipeline.intelligence.protocol import (
    IntelligenceProvider,
    IntelligenceStage,
    InvocationResult,
)

__all__ = [
    "IntelligenceProvider",
    "InvocationResult",
    "IntelligenceStage",
]
