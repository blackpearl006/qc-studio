"""QC-Studio data models package.

This package defines all Pydantic models used throughout QC-Studio.
"""

from .gamification_models import (
    ArcadeProgression,
    CalibrationSummary,
    RaterPreferences,
    RaterProfile,
    sanitize_rater_id,
)
from .qc_models import (
    MetricQC,
    QCRecord,
    RatingConfig,
    QCTask,
    QCConfig,
    QCDecision,
    QCStatusRow,
)

# Lazily exported to avoid a circular import when ``gamification.arsenal`` imports
# ``models.gamification_models`` before ``WeaponClass`` is defined.
_SENTINEL_MODEL_EXPORTS = frozenset(
    {
        "ActiveSentinelProbe",
        "QCRule",
        "ReferenceAnchor",
        "ReferenceDocument",
        "SentinelAttemptRecord",
        "SentinelItem",
        "SentinelManifest",
    }
)


def __getattr__(name: str):
    """Lazily resolve Sentinel model re-exports via PEP 562."""
    if name in _SENTINEL_MODEL_EXPORTS:
        from . import sentinel_models

        value = getattr(sentinel_models, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Public API
__all__ = [
    "ActiveSentinelProbe",
    "ArcadeProgression",
    "CalibrationSummary",
    "MetricQC",
    "QCRecord",
    "QCRule",
    "RatingConfig",
    "QCTask",
    "QCConfig",
    "QCDecision",
    "QCStatusRow",
    "RaterPreferences",
    "RaterProfile",
    "ReferenceAnchor",
    "ReferenceDocument",
    "SentinelAttemptRecord",
    "SentinelItem",
    "SentinelManifest",
    "sanitize_rater_id",
]
