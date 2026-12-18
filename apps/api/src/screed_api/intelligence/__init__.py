"""Job intelligence: normalization, structured extraction, classification, quality.

Deterministic and versioned. See ``enrichment.py`` for precedence rules and
anti-fabrication guards, and ``taxonomy.py`` for vocabularies and rules.
"""

from screed_api.intelligence.enrichment import (
    CLASSIFIER_VERSION,
    Enrichment,
    EnrichmentInput,
    Extractor,
    Proposal,
    RuleBasedExtractor,
    description_to_text,
    enrich,
)

__all__ = [
    "CLASSIFIER_VERSION",
    "Enrichment",
    "EnrichmentInput",
    "Extractor",
    "Proposal",
    "RuleBasedExtractor",
    "description_to_text",
    "enrich",
]
