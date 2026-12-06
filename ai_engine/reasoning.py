"""Explainable reasoning step generator for TrustChain AI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping, Sequence

from ai_engine.confidence import REVIEW_CONFIDENCE_THRESHOLD, ConfidenceAssessment
from ai_engine.predictor import PredictionResult
from evidence.conflict_detector import DetectedConflict
from evidence.extractor import ExtractedEvidence
from evidence.missing_info import MissingFieldInfo


@dataclass
class ReasoningStep:
    """Single human-readable audit reasoning step."""

    step_order: int
    step_type: str  # observed_evidence | missing_info | conflict_analysis | model_prediction | confidence_audit | rule_conclusion
    step_description: str


def generate_reasoning_steps(
    ticket: Mapping[str, Any],
    evidence_items: Sequence[ExtractedEvidence],
    missing_info: Sequence[MissingFieldInfo],
    conflicts: Sequence[DetectedConflict],
    prediction: PredictionResult,
    confidence: ConfidenceAssessment,
) -> List[ReasoningStep]:
    """Generate ordered, transparent reasoning steps separating observations, ML, and rules."""
    steps: List[ReasoningStep] = []

    def _add(step_type: str, description: str) -> None:
        steps.append(
            ReasoningStep(
                step_order=len(steps) + 1,
                step_type=step_type,
                step_description=description,
            )
        )

    # 1. Observed evidence items
    for ev in evidence_items:
        origin_label = (
            "Customer-reported" if ev.origin == "customer_reported" else "System-observed"
        )
        _add(
            "observed_evidence",
            f"[Observed Evidence] {origin_label} ({ev.source_name}, reliability {ev.reliability_score:.2f}): {ev.evidence_text}",
        )

    # 2. Missing or invalid information
    if missing_info:
        missing_summary = "; ".join(
            f"{m.missing_field} ({m.importance} importance, {m.status})"
            for m in missing_info
        )
        _add(
            "missing_info",
            f"[Missing Information] Incomplete or invalid fields identified: {missing_summary}.",
        )
    else:
        _add(
            "missing_info",
            "[Missing Information] All monitored severity and telemetry fields were provided.",
        )

    # 3. Conflict analysis
    if conflicts:
        for conflict in conflicts:
            _add(
                "conflict_analysis",
                f"[Conflict Analysis] Conflicting evidence detected: {conflict.conflict_description}",
            )
    else:
        _add(
            "conflict_analysis",
            "[Conflict Analysis] No contradictory evidence was detected across available sources.",
        )

    # 4. ML model prediction (raw vs calibrated probabilities)
    if prediction.used_calibrated and prediction.calibrated_probability is not None:
        prob_detail = (
            f"calibrated probability {prediction.calibrated_probability:.3f} "
            f"(raw model probability {prediction.raw_probability:.3f})"
        )
    else:
        prob_detail = f"raw model probability {prediction.raw_probability:.3f}"

    _add(
        "model_prediction",
        f"[Model Prediction] ML classifier ({prediction.model_name}) predicted "
        f"{prediction.predicted_priority} priority for category '{ticket.get('category')}' with {prob_detail}.",
    )

    # 5. Confidence audit
    if confidence.reduction_factors:
        reasons = " ".join(confidence.reduction_factors)
        _add(
            "confidence_audit",
            f"[Confidence Audit] Final confidence adjusted from {confidence.base_probability:.3f} "
            f"to {confidence.final_confidence:.3f}. {reasons}",
        )
    else:
        _add(
            "confidence_audit",
            f"[Confidence Audit] No audit penalties applied; final confidence is {confidence.final_confidence:.3f}.",
        )

    # 6. Rule-based conclusion
    if confidence.decision_status == "NEEDS_REVIEW":
        triggers = []
        if conflicts:
            triggers.append("conflicting evidence")
        if any(m.status == "invalid" for m in missing_info):
            triggers.append("invalid field value(s)")
        if confidence.final_confidence < REVIEW_CONFIDENCE_THRESHOLD:
            triggers.append(
                f"confidence {confidence.final_confidence:.3f} below {REVIEW_CONFIDENCE_THRESHOLD:.2f} threshold"
            )
        if sum(1 for m in missing_info if m.importance == "High") >= 2:
            triggers.append("multiple high-importance missing fields")
        trigger_text = ", ".join(triggers) if triggers else "audit uncertainty rules"
        _add(
            "rule_conclusion",
            f"[Rule-Based Conclusion] Decision marked NEEDS_REVIEW due to {trigger_text}.",
        )
    else:
        _add(
            "rule_conclusion",
            f"[Rule-Based Conclusion] Decision marked DECIDED as {prediction.predicted_priority} priority "
            f"with confidence {confidence.final_confidence:.3f}.",
        )

    return steps
