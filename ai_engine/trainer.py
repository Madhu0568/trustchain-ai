"""Scikit-learn training, evaluation, calibration, and persistence pipeline."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Tuple

import joblib
import pandas as pd
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from ai_engine.features import (
    CATEGORICAL_FEATURES,
    INPUT_FEATURES,
    NUMERIC_FEATURES,
    TARGET_COLUMN,
    TEXT_FEATURE,
    clean_text_series,
    prepare_feature_dataframe,
)

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_MODEL_PATH = ARTIFACTS_DIR / "priority_model.joblib"
DEFAULT_METRICS_PATH = ARTIFACTS_DIR / "model_metrics.json"
DEFAULT_DATASET_PATH = Path(__file__).resolve().parent.parent / "data" / "support_tickets.csv"
RANDOM_SEED = 42


def build_preprocessor() -> ColumnTransformer:
    """Create the ColumnTransformer for TF-IDF text, categorical, and numeric features."""
    text_pipeline = Pipeline(
        steps=[
            (
                "clean_text",
                FunctionTransformer(clean_text_series, validate=False),
            ),
            (
                "tfidf",
                TfidfVectorizer(
                    max_features=300,
                    ngram_range=(1, 2),
                    stop_words="english",
                ),
            ),
        ]
    )

    categorical_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="constant", fill_value="Missing")),
            ("encoder", OneHotEncoder(handle_unknown="ignore")),
        ]
    )

    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("text", text_pipeline, TEXT_FEATURE),
            ("categorical", categorical_pipeline, CATEGORICAL_FEATURES),
            ("numeric", numeric_pipeline, NUMERIC_FEATURES),
        ]
    )


def _evaluate_predictions(y_true: pd.Series, y_pred: Any) -> Dict[str, Any]:
    """Compute classification metrics on a held-out evaluation split."""
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precision_weighted": round(
            float(precision_score(y_true, y_pred, average="weighted", zero_division=0)), 4
        ),
        "recall_weighted": round(
            float(recall_score(y_true, y_pred, average="weighted", zero_division=0)), 4
        ),
        "f1_weighted": round(
            float(f1_score(y_true, y_pred, average="weighted", zero_division=0)), 4
        ),
        "f1_macro": round(
            float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4
        ),
        "classification_report": classification_report(
            y_true, y_pred, output_dict=True, zero_division=0
        ),
    }


def train_and_evaluate(
    csv_path: Path | str = DEFAULT_DATASET_PATH,
    model_path: Path | str = DEFAULT_MODEL_PATH,
    metrics_path: Path | str = DEFAULT_METRICS_PATH,
    test_size: float = 0.2,
    random_state: int = RANDOM_SEED,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Train candidate pipelines, select the best model, calibrate probabilities, and persist artifacts."""
    df = pd.read_csv(csv_path)
    df = df.dropna(subset=[TARGET_COLUMN]).copy()
    if df.empty:
        raise ValueError("Training dataset has no labeled rows.")

    X = prepare_feature_dataframe(df[INPUT_FEATURES])
    y = df[TARGET_COLUMN].astype(str).str.strip()

    class_counts = y.value_counts()
    can_stratify = len(class_counts) > 1 and int(class_counts.min()) >= 2 and int(len(df) * test_size) >= len(class_counts)
    stratify_arg = y if can_stratify else None

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=test_size,
        random_state=random_state,
        stratify=stratify_arg,
    )

    candidates = {
        "logistic_regression": LogisticRegression(
            max_iter=1000, random_state=random_state
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=200, random_state=random_state
        ),
        "gradient_boosting": GradientBoostingClassifier(
            n_estimators=150, random_state=random_state
        ),
    }

    candidate_results: Dict[str, Dict[str, Any]] = {}
    fitted_pipelines: Dict[str, Pipeline] = {}

    for name, classifier in candidates.items():
        pipeline = Pipeline(
            steps=[
                ("preprocessor", build_preprocessor()),
                ("classifier", classifier),
            ]
        )
        pipeline.fit(X_train, y_train)
        y_pred = pipeline.predict(X_test)
        candidate_results[name] = _evaluate_predictions(y_test, y_pred)
        fitted_pipelines[name] = pipeline

    best_name = max(
        candidate_results.keys(),
        key=lambda k: (
            candidate_results[k]["f1_weighted"],
            candidate_results[k]["accuracy"],
        ),
    )
    best_pipeline = fitted_pipelines[best_name]

    train_min_count = int(y_train.value_counts().min())
    calibrated_model = None
    calibration_info: Dict[str, Any] = {
        "applied": False,
        "method": None,
        "cv_folds": 0,
        "reason": "Insufficient samples per class in training split for cross-validated calibration.",
    }

    if train_min_count >= 3 and len(y_train.unique()) > 1:
        cv_folds = min(5, train_min_count)
        calibrated_model = CalibratedClassifierCV(
            estimator=clone(best_pipeline),
            method="sigmoid",
            cv=cv_folds,
        )
        calibrated_model.fit(X_train, y_train)
        cal_pred = calibrated_model.predict(X_test)
        cal_metrics = _evaluate_predictions(y_test, cal_pred)
        calibration_info = {
            "applied": True,
            "method": "sigmoid",
            "cv_folds": cv_folds,
            "calibrated_test_metrics": {
                "accuracy": cal_metrics["accuracy"],
                "precision_weighted": cal_metrics["precision_weighted"],
                "recall_weighted": cal_metrics["recall_weighted"],
                "f1_weighted": cal_metrics["f1_weighted"],
            },
        }

    trained_at = datetime.now(timezone.utc).isoformat()
    model_bundle = {
        "raw_model": best_pipeline,
        "calibrated_model": calibrated_model,
        "best_model_name": best_name,
        "classes": [str(c) for c in best_pipeline.classes_],
        "feature_columns": list(INPUT_FEATURES),
        "trained_at": trained_at,
    }

    target_model_path = Path(model_path)
    target_model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model_bundle, target_model_path)

    metrics_payload = {
        "best_model_name": best_name,
        "trained_at": trained_at,
        "dataset_path": str(csv_path),
        "total_samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "stratified_split": bool(can_stratify),
        "input_features": list(INPUT_FEATURES),
        "target_column": TARGET_COLUMN,
        "class_distribution": {str(k): int(v) for k, v in class_counts.to_dict().items()},
        "best_model_metrics": {
            k: v
            for k, v in candidate_results[best_name].items()
            if k != "classification_report"
        },
        "calibration": calibration_info,
        "candidates": candidate_results,
    }

    target_metrics_path = Path(metrics_path)
    target_metrics_path.parent.mkdir(parents=True, exist_ok=True)
    target_metrics_path.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")

    return model_bundle, metrics_payload


def main() -> None:
    """CLI entry point to train and evaluate the priority classification model."""
    parser = argparse.ArgumentParser(
        description="Train and evaluate the TrustChain AI ticket priority classifier."
    )
    parser.add_argument("--csv", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--model-out", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--metrics-out", type=Path, default=DEFAULT_METRICS_PATH)
    args = parser.parse_args()

    _, metrics = train_and_evaluate(
        csv_path=args.csv,
        model_path=args.model_out,
        metrics_path=args.metrics_out,
    )
    print(f"Best model: {metrics['best_model_name']}")
    print("Test metrics:", json.dumps(metrics["best_model_metrics"], indent=2))
    print(f"Calibration applied: {metrics['calibration']['applied']}")


if __name__ == "__main__":
    main()
