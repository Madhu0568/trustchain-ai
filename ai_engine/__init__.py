"""AI/ML decision engine, confidence estimation, and explainable reasoning package."""

from ai_engine.confidence import ConfidenceAssessment, assess_confidence
from ai_engine.features import INPUT_FEATURES, PRIORITY_CLASSES, prepare_feature_dataframe
from ai_engine.predictor import (
    ModelNotTrainedError,
    PredictionResult,
    load_model_bundle,
    predict_ticket,
)
from ai_engine.reasoning import ReasoningStep, generate_reasoning_steps
from ai_engine.trainer import (
    DEFAULT_DATASET_PATH,
    DEFAULT_METRICS_PATH,
    DEFAULT_MODEL_PATH,
    train_and_evaluate,
)

__all__ = [
    "ConfidenceAssessment",
    "DEFAULT_DATASET_PATH",
    "DEFAULT_METRICS_PATH",
    "DEFAULT_MODEL_PATH",
    "INPUT_FEATURES",
    "ModelNotTrainedError",
    "PRIORITY_CLASSES",
    "PredictionResult",
    "ReasoningStep",
    "assess_confidence",
    "generate_reasoning_steps",
    "load_model_bundle",
    "predict_ticket",
    "prepare_feature_dataframe",
    "train_and_evaluate",
]
