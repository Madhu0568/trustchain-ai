"""Shared feature definitions and DataFrame preparation for TrustChain AI ML pipeline."""

from __future__ import annotations

from typing import Any, List, Mapping, Sequence

import numpy as np
import pandas as pd

TEXT_FEATURE = "customer_message"
CATEGORICAL_FEATURES: List[str] = ["category", "reported_severity", "system_status"]
NUMERIC_FEATURES: List[str] = ["affected_users", "transaction_failure_rate"]
INPUT_FEATURES: List[str] = [TEXT_FEATURE, *CATEGORICAL_FEATURES, *NUMERIC_FEATURES]
TARGET_COLUMN = "actual_priority"
PRIORITY_CLASSES: List[str] = ["Critical", "High", "Medium", "Low"]


def clean_text_series(values: Any) -> pd.Series:
    """Convert a 1D/2D text input into a clean string Series for TF-IDF."""
    if isinstance(values, pd.DataFrame):
        series = values.iloc[:, 0]
    elif isinstance(values, pd.Series):
        series = values
    else:
        arr = np.asarray(values)
        if arr.ndim > 1:
            arr = arr[:, 0]
        series = pd.Series(arr)
    return series.fillna("").astype(str).str.strip()


def prepare_feature_dataframe(
    records: Sequence[Mapping[str, Any]] | pd.DataFrame,
) -> pd.DataFrame:
    """Build a leakage-free input DataFrame with standardized types for the 6 input features."""
    if isinstance(records, pd.DataFrame):
        df = records.copy()
    else:
        df = pd.DataFrame(list(records))

    prepared = pd.DataFrame(index=df.index)

    if TEXT_FEATURE in df.columns:
        prepared[TEXT_FEATURE] = df[TEXT_FEATURE].fillna("").astype(str).str.strip()
    else:
        prepared[TEXT_FEATURE] = ""

    for col in CATEGORICAL_FEATURES:
        if col in df.columns:
            series = df[col].where(df[col].notna(), None)
            prepared[col] = series.apply(
                lambda val: str(val).strip()
                if val is not None and str(val).strip() != ""
                else np.nan
            )
        else:
            prepared[col] = np.nan

    for col in NUMERIC_FEATURES:
        if col in df.columns:
            numeric = pd.to_numeric(df[col], errors="coerce")
            if col == "affected_users":
                numeric = numeric.where(numeric >= 0, np.nan)
            elif col == "transaction_failure_rate":
                numeric = numeric.where((numeric >= 0.0) & (numeric <= 100.0), np.nan)
            prepared[col] = numeric
        else:
            prepared[col] = np.nan

    return prepared[INPUT_FEATURES]
