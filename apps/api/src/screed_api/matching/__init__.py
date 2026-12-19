"""Deterministic job matching (Batch 3): pure engine plus persistence."""

from screed_api.matching.engine import (
    DEFAULT_CONFIG,
    MODEL_BASE_VERSION,
    JobFacts,
    MatchResult,
    ScoringConfig,
    evaluate,
)

__all__ = [
    "DEFAULT_CONFIG",
    "MODEL_BASE_VERSION",
    "JobFacts",
    "MatchResult",
    "ScoringConfig",
    "evaluate",
]
