"""Model loading and priority inference for TrustChain AI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import joblib

from ai_engine.features import prepare_feature_dataframe
from ai_engine.trainer import DEFAULT_MODEL_PATH


class ModelNotTrainedError(RuntimeError):
    """Raised when no trained priority model artifact is available."""


@dataclass
class PredictionResult:
    """Outputs of running the ML priority classifier on a single ticket."""

    predicted_priority: str
    raw_probabilities: Dict[str, float]
    calibrated_probabilities: Optional[Dict[str, float]]
    raw_probability: float
    calibrated_probability: Optional[float]
    used_calibrated: bool
    model_name: str


def load_model_bundle(model_path: Path | str = DEFAULT_MODEL_PATH) -> Dict[str, Any]:
    """Load the persisted joblib model bundle from disk."""
    path = Path(model_path)
    if not path.exists():
        raise ModelNotTrainedError(
            f"Trained model artifact not found at '{path}'. Run `python -m ai_engine.trainer` first."
        )
    return joblib.load(path)


def predict_ticket(
    ticket: Mapping[str, Any],
    bundle: Optional[Mapping[str, Any]] = None,
    model_path: Path | str = DEFAULT_MODEL_PATH,
) -> PredictionResult:
    """Predict ticket priority with raw and calibrated class probabilities."""
    loaded = bundle if bundle is not None else load_model_bundle(model_path)
    raw_model = loaded["raw_model"]
    calibrated_model = loaded.get("calibrated_model")
    classes = [str(c) for c in loaded["classes"]]

    features_df = prepare_feature_dataframe([ticket])

    raw_probs_arr = raw_model.predict_proba(features_df)[0]
    raw_probs = {cls: round(float(prob), 4) for cls, prob in zip(classes, raw_probs_arr)}

    cal_probs: Optional[Dict[str, float]] = None
    if calibrated_model is not None:
        cal_classes = [str(c) for c in calibrated_model.classes_]
        cal_probs_arr = calibrated_model.predict_proba(features_df)[0]
        cal_probs = {
            cls: round(float(prob), 4) for cls, prob in zip(cal_classes, cal_probs_arr)
        }
        predicted_priority = max(cal_probs, key=cal_probs.__getitem__)
        calibrated_probability: Optional[float] = cal_probs[predicted_priority]
        raw_probability = raw_probs.get(predicted_priority, max(raw_probs.values()))
        used_calibrated = True
    else:
        predicted_priority = max(raw_probs, key=raw_probs.__getitem__)
        calibrated_probability = None
        raw_probability = raw_probs[predicted_priority]
        used_calibrated = False

    return PredictionResult(
        predicted_priority=predicted_priority,
        raw_probabilities=raw_probs,
        calibrated_probabilities=cal_probs,
        raw_probability=round(float(raw_probability), 4),
        calibrated_probability=(
            round(float(calibrated_probability), 4)
            if calibrated_probability is not None
            else None
        ),
        used_calibrated=used_calibrated,
        model_name=str(loaded.get("best_model_name", "unknown")),
    )
