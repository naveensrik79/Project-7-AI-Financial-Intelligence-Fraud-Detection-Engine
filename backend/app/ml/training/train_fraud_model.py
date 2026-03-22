"""
XGBoost fraud classifier training.

Trains an XGBoost binary classifier on transaction features to predict fraud probability.
Exports to ONNX format for production serving via OnnxFraudInferenceService.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .data_prep import FEATURE_COLUMNS, TARGET_COLUMN, get_feature_matrix

logger = logging.getLogger(__name__)


# ─── Default hyperparameters ──────────────────────────────────────────────────

DEFAULT_PARAMS: Dict[str, Any] = {
    "objective": "binary:logistic",
    "n_estimators": 400,
    "max_depth": 6,
    "learning_rate": 0.04,
    "subsample": 0.85,
    "colsample_bytree": 0.80,
    "min_child_weight": 3,
    "gamma": 0.1,
    "reg_alpha": 0.1,
    "reg_lambda": 1.0,
    "tree_method": "hist",          # Fast histogram method
    "eval_metric": ["logloss", "auc"],
    "random_state": 42,
    "n_jobs": -1,
    "verbosity": 0,
}


# ─── Training ─────────────────────────────────────────────────────────────────

def train_fraud_classifier(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[Any, Dict[str, float]]:
    """Train an XGBoost binary fraud classifier.

    Args:
        X_train: Training feature matrix (n_samples, n_features).
        y_train: Training labels (0/1).
        X_val: Validation feature matrix.
        y_val: Validation labels.
        params: Optional override of DEFAULT_PARAMS.

    Returns:
        (trained_model, metrics_dict)
    """
    try:
        from xgboost import XGBClassifier
    except ImportError:
        logger.warning("xgboost not installed — using sklearn GradientBoostingClassifier as fallback")
        return _train_sklearn_fallback(X_train, y_train, X_val, y_val)

    p = {**DEFAULT_PARAMS, **(params or {})}

    # Handle class imbalance via scale_pos_weight
    neg = int((y_train == 0).sum())
    pos = int((y_train == 1).sum())
    if pos > 0:
        p["scale_pos_weight"] = neg / pos
        logger.info("Class imbalance — scale_pos_weight=%.1f (neg=%d, pos=%d)", p["scale_pos_weight"], neg, pos)

    model = XGBClassifier(**p, early_stopping_rounds=30)
    model.fit(
        X_train, y_train,
        eval_set=[(X_val, y_val)],
        verbose=False,
    )
    best_iter = model.best_iteration
    logger.info("Training complete — best iteration: %d", best_iter)

    metrics = evaluate_model(model, X_val, y_val)
    metrics["best_iteration"] = float(best_iter)
    return model, metrics


def _train_sklearn_fallback(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
) -> Tuple[Any, Dict[str, float]]:
    """Fallback trainer using sklearn GradientBoosting when xgboost is unavailable."""
    from sklearn.ensemble import GradientBoostingClassifier
    model = GradientBoostingClassifier(
        n_estimators=200,
        max_depth=5,
        learning_rate=0.05,
        subsample=0.8,
        random_state=42,
    )
    model.fit(X_train, y_train)
    metrics = evaluate_model(model, X_val, y_val)
    return model, metrics


# ─── Evaluation ───────────────────────────────────────────────────────────────

def evaluate_model(model: Any, X: np.ndarray, y: np.ndarray) -> Dict[str, float]:
    """Compute comprehensive classification metrics.

    Args:
        model: Trained classifier with predict / predict_proba methods.
        X: Feature matrix.
        y: True labels.

    Returns:
        Dict with accuracy, precision, recall, f1, roc_auc, pr_auc, avg_precision.
    """
    from sklearn.metrics import (
        accuracy_score, precision_score, recall_score, f1_score,
        roc_auc_score, average_precision_score,
    )

    y_pred = model.predict(X)
    y_prob = model.predict_proba(X)[:, 1] if hasattr(model, "predict_proba") else y_pred

    metrics = {
        "accuracy":       round(float(accuracy_score(y, y_pred)), 4),
        "precision":      round(float(precision_score(y, y_pred, zero_division=0)), 4),
        "recall":         round(float(recall_score(y, y_pred, zero_division=0)), 4),
        "f1":             round(float(f1_score(y, y_pred, zero_division=0)), 4),
        "roc_auc":        round(float(roc_auc_score(y, y_prob)), 4),
        "pr_auc":         round(float(average_precision_score(y, y_prob)), 4),
    }
    logger.info(
        "Metrics — Acc=%.4f  P=%.4f  R=%.4f  F1=%.4f  AUC=%.4f  PR-AUC=%.4f",
        metrics["accuracy"], metrics["precision"], metrics["recall"],
        metrics["f1"], metrics["roc_auc"], metrics["pr_auc"],
    )
    return metrics


# ─── ONNX export ──────────────────────────────────────────────────────────────

def export_to_onnx(
    model: Any,
    feature_names: list[str],
    output_path: str,
    opset_version: int = 17,
) -> str:
    """Export a trained XGBoost / sklearn model to ONNX.

    Args:
        model: Trained classifier.
        feature_names: Ordered list of feature names (must match training order).
        output_path: Where to write the .onnx file.
        opset_version: ONNX opset (default 17 for 2025 compatibility).

    Returns:
        Absolute path to written file.
    """
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)

    # Try XGBoost native ONNX export first
    try:
        from xgboost import XGBClassifier
        if isinstance(model, XGBClassifier):
            return _xgb_to_onnx(model, feature_names, p, opset_version)
    except ImportError:
        pass

    # Fallback: sklearn pipeline via skl2onnx
    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
        initial_type = [("float_input", FloatTensorType([None, len(feature_names)]))]
        onnx_model = convert_sklearn(model, initial_types=initial_type, target_opset=opset_version)
        # Embed feature names in metadata
        meta = onnx_model.metadata_props.add()
        meta.key = "input_features"
        meta.value = json.dumps(feature_names)
        meta2 = onnx_model.metadata_props.add()
        meta2.key = "model_type"
        meta2.value = "fraud_classifier"
        with open(p, "wb") as f:
            f.write(onnx_model.SerializeToString())
        logger.info("Exported sklearn model → %s (opset=%d)", p, opset_version)
        return str(p.resolve())
    except ImportError:
        logger.warning("skl2onnx not installed — saving as joblib instead")
        import joblib
        joblib_path = p.with_suffix(".joblib")
        joblib.dump({"model": model, "feature_names": feature_names}, joblib_path)
        return str(joblib_path.resolve())


def _xgb_to_onnx(model: Any, feature_names: list[str], output_path: Path, opset: int) -> str:
    """XGBoost-specific ONNX export using skl2onnx or onnxmltools."""
    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
        initial_type = [("float_input", FloatTensorType([None, len(feature_names)]))]
        onnx_model = convert_sklearn(model, initial_types=initial_type, target_opset=opset)
    except Exception:
        try:
            from onnxmltools import convert_xgboost
            from onnxmltools.convert.common.data_types import FloatTensorType
            initial_type = [("float_input", FloatTensorType([None, len(feature_names)]))]
            onnx_model = convert_xgboost(model, initial_types=initial_type, target_opset=opset)
        except Exception as exc2:
            raise RuntimeError(f"ONNX export failed: {exc2}") from exc2

    # Embed feature name metadata for inference ordering
    import onnx
    meta = onnx_model.metadata_props.add()
    meta.key = "input_features"
    meta.value = json.dumps(feature_names)
    meta2 = onnx_model.metadata_props.add()
    meta2.key = "model_type"
    meta2.value = "fraud_classifier"

    with open(output_path, "wb") as f:
        f.write(onnx_model.SerializeToString())
    logger.info("Exported XGBoost ONNX → %s (opset=%d)", output_path, opset)
    return str(output_path.resolve())


# ─── CLI entrypoint ───────────────────────────────────────────────────────────

def main(
    data_path: Optional[str] = None,
    output_dir: str = "./models",
    n_samples: int = 15_000,
) -> Dict[str, Any]:
    """Train, evaluate, and export the fraud classifier.

    Returns:
        Dict with metrics and output paths.
    """
    from .data_prep import generate_synthetic_dataset, load_transaction_dataset, split_dataset
    from .evaluate import generate_evaluation_report

    logger.info("=== Fraud Classifier Training ===")

    # Load or generate data
    if data_path:
        df = load_transaction_dataset(data_path, limit=50_000)
    else:
        logger.info("No data path — generating synthetic dataset (%d samples)", n_samples)
        df = generate_synthetic_dataset(n_samples=n_samples)

    train_df, val_df, test_df = split_dataset(df)
    X_train, y_train = get_feature_matrix(train_df)
    X_val, y_val = get_feature_matrix(val_df)
    X_test, y_test = get_feature_matrix(test_df)

    # Train
    model, val_metrics = train_fraud_classifier(X_train, y_train, X_val, y_val)

    # Final test evaluation
    test_metrics = evaluate_model(model, X_test, y_test)
    logger.info("Test metrics: %s", test_metrics)

    # Export ONNX
    onnx_path = export_to_onnx(model, FEATURE_COLUMNS, f"{output_dir}/fraud_classifier_v1.onnx")

    # Save report
    generate_evaluation_report(test_metrics, "fraud_classifier", output_dir)

    return {
        "model": model,
        "val_metrics": val_metrics,
        "test_metrics": test_metrics,
        "onnx_path": onnx_path,
    }


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Train XGBoost fraud classifier")
    parser.add_argument("--data-path", default=None, help="Path to SQLite DB or parquet dataset")
    parser.add_argument("--output-dir", default="./models", help="Output directory for model artifacts")
    parser.add_argument("--n-samples", type=int, default=15_000, help="Synthetic sample count if no data-path")
    args = parser.parse_args()
    result = main(args.data_path, args.output_dir, args.n_samples)
    print("\nFraud Classifier Training Complete:")
    print(json.dumps(result["test_metrics"], indent=2))
