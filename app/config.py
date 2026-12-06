"""Application configuration for TrustChain AI."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    """Default configuration settings."""

    SECRET_KEY: str = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
    DATABASE: str = os.environ.get(
        "TRUSTCHAIN_DB_PATH",
        str(BASE_DIR / "database" / "trustchain.db"),
    )
    MODEL_PATH: str = os.environ.get(
        "TRUSTCHAIN_MODEL_PATH",
        str(BASE_DIR / "ai_engine" / "artifacts" / "priority_model.joblib"),
    )
    METRICS_PATH: str = os.environ.get(
        "TRUSTCHAIN_METRICS_PATH",
        str(BASE_DIR / "ai_engine" / "artifacts" / "model_metrics.json"),
    )
    DEBUG: bool = os.environ.get("FLASK_DEBUG", "1") == "1"
