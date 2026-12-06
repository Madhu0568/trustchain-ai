"""Transparent, deterministic confidence estimation for TrustChain AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Sequence

from ai_engine.predictor import PredictionResult
from evidence.conflict_detector import DetectedConflict
from evidence.extractor import ExtractedEvidence
from evidence.missing_info import MissingFieldInfo

MISSING_PENALTIES = {
    "High": 0.08,
    "Medium": 0.04,
    "Low": 0.02,
}
MAX_MISSING_PENALTY = 0.30
PER_CONFLICT_PENALTY = 0.18
MAX_CONFLICT_PENALTY = 0.36
RELIABILITY_BASELINE = 0.80
REVIEW_CONFIDENCE_THRESHOLD = 0.65


@dataclass
class ConfidenceAssessment:
    """Full breakdown of model probability and audit-based confidence adjustments."""

    raw_probability: float
    calibrated_probability: float | None
    used_calibrated: bool
    base_probability: float
    missing_penalty: float
    conflict_penalty: float
    reliability_penalty: float
    mean_source_reliability: float
    final_confidence: float
    decision_status: str  # "DECIDED" or "NEEDS_REVIEW"
    reduction_factors: List[str] = field(default_factory=list)


def assess_confidence(
    prediction: PredictionResult,
    missing_info: Sequence[MissingFieldInfo],
    conflicts: Sequence[DetectedConflict],
    evidence_items: Sequence[ExtractedEvidence],
) -> ConfidenceAssessment:
    """Compute calibrated and audit-adjusted confidence without inflating probability."""
    raw_base = (
        prediction.calibrated_probability
        if prediction.used_calibrated and prediction.calibrated_probability is not None
        else prediction.raw_probability
    )
    base_prob = round(max(0.0, min(1.0, float(raw_base))), 4)

    reduction_factors: List[str] = []

    # 1. Missing or invalid information penalty
    raw_missing_penalty = sum(
        MISSING_PENALTIES.get(item.importance, 0.04) for item in missing_info
    )
    missing_penalty = round(min(MAX_MISSING_PENALTY, raw_missing_penalty), 4)
    if missing_penalty > 0:
        fields = ", ".join(
            f"{m.missing_field} ({m.importance}, {m.status})" for m in missing_info
        )
        reduction_factors.append(
            f"Missing/invalid fields reduced confidence by {missing_penalty:.3f}: {fields}."
        )

    # 2. Conflicting evidence penalty (deduplicated by underlying contradiction group)
    unique_conflict_groups = {
        getattr(c, "conflict_group", "") or (c.evidence_index_1, c.evidence_index_2, c.conflict_code)
        for c in conflicts
    }
    effective_conflicts = len(unique_conflict_groups)
    conflict_penalty = round(
        min(MAX_CONFLICT_PENALTY, effective_conflicts * PER_CONFLICT_PENALTY), 4
    )
    if conflict_penalty > 0:
        reduction_factors.append(
            f"{effective_conflicts} distinct contradiction(s) ({len(conflicts)} conflict pair(s)) "
            f"reduced confidence by {conflict_penalty:.3f}."
        )

    # 3. Source reliability penalty averaged over unique source names
    unique_sources = {ev.source_name: ev.reliability_score for ev in evidence_items}
    if unique_sources:
        mean_rel = sum(unique_sources.values()) / len(unique_sources)
    else:
        mean_rel = 0.50
    mean_rel = round(mean_rel, 4)

    if mean_rel < RELIABILITY_BASELINE:
        reliability_penalty = round((RELIABILITY_BASELINE - mean_rel) * 0.25, 4)
        reduction_factors.append(
            f"Average source reliability ({mean_rel:.3f}) below {RELIABILITY_BASELINE:.2f} "
            f"reduced confidence by {reliability_penalty:.3f}."
        )
    else:
        reliability_penalty = 0.0

    adjusted = base_prob - missing_penalty - conflict_penalty - reliability_penalty
    floor = min(base_prob, 0.05)
    final_confidence = round(max(0.0, min(base_prob, max(floor, adjusted))), 4)

    high_missing_count = sum(1 for item in missing_info if item.importance == "High")
    invalid_count = sum(1 for item in missing_info if item.status == "invalid")
    needs_review = (
        len(conflicts) > 0
        or final_confidence < REVIEW_CONFIDENCE_THRESHOLD
        or high_missing_count >= 2
        or invalid_count > 0
    )
    decision_status = "NEEDS_REVIEW" if needs_review else "DECIDED"

    return ConfidenceAssessment(
        raw_probability=round(max(0.0, min(1.0, float(prediction.raw_probability))), 4),
        calibrated_probability=(
            round(max(0.0, min(1.0, float(prediction.calibrated_probability))), 4)
            if prediction.calibrated_probability is not None
            else None
        ),
        used_calibrated=prediction.used_calibrated,
        base_probability=base_prob,
        missing_penalty=missing_penalty,
        conflict_penalty=conflict_penalty,
        reliability_penalty=reliability_penalty,
        mean_source_reliability=mean_rel,
        final_confidence=final_confidence,
        decision_status=decision_status,
        reduction_factors=reduction_factors,
    )
