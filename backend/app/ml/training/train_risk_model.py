"""
Risk scorer training.

Trains a GradientBoosting risk scoring model that produces a composite
0.0–1.0 risk probability, combining ML signals, velocity, and entity context.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .data_prep import FEATURE_COLUMNS, TARGET_COLUMN, get_feature_matrix

logger = logging.getLogger(__name__)


# ─── Risk scoring features (subset focused on entity/velocity context) ────────

RISK_FEATURES: list[str] = [
    "tx_amount", "tx_amount_log",
    "entity_risk_level", "kyc_status_num", "account_age_days",
    "count_1h", "count_6h", "count_24h", "count_7d", "count_30d",
    "sum_amount_1h", "sum_amount_24h", "sum_amount_7d", "sum_amount_30d",
    "avg_amount_30d", "std_amount_30d",
    "unique_countries_24h", "unique_countries_30d",
    "amount_zscore", "amount_vs_mean_ratio",
    "new_device_flag", "new_ip_flag",
    "country_change_freq", "country_risk_score", "ip_risk_score",
    "in_degree_30d", "out_degree_30d", "cluster_coeff_proxy",
    "connected_component_size",
    "hour_of_day", "day_of_week",
]


# ─── Training ─────────────────────────────────────────────────────────────────

def train_risk_scorer(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: Optional[np.ndarray] = None,
    y_val: Optional[np.ndarray] = None,
) -> Tuple[Pipeline, Dict[str, float]]:
    """Train a GradientBoosting risk scorer.

    Args:
        X_train: Training features (n_samples, len(RISK_FEATURES)).
        y_train: Binary labels.
        X_val: Optional validation features for reporting.
        y_val: Optional validation labels.

    Returns:
        (fitted_pipeline, metrics_dict)
    """
    try:
        # Prefer LightGBM if available — faster and more accurate
        import lightgbm as lgb
        logger.info("Using LightGBM for risk scorer")
        return _train_lgbm(X_train, y_train, X_val, y_val)
    except ImportError:
        pass

    # GradientBoosting from sklearn
    logger.info("Using sklearn GradientBoostingClassifier for risk scorer")
    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("gbm", GradientBoostingClassifier(
            n_estimators=250,
            max_depth=5,
            learning_rate=0.05,
            subsample=0.85,
            min_samples_leaf=10,
            random_state=42,
        )),
    ])
    pipeline.fit(X_train, y_train)

    metrics: Dict[str, float] = {}
    if X_val is not None and y_val is not None:
        metrics = evaluate_risk_scorer(pipeline, X_val, y_val)
    return pipeline, metrics


def _train_lgbm(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: Optional[np.ndarray],
    y_val: Optional[np.ndarray],
) -> Tuple[Any, Dict[str, float]]:
    """LightGBM risk scorer (preferred when available)."""
    import lightgbm as lgb

    neg = int((y_train == 0).sum())
    pos = int((y_train == 1).sum())
    scale_pos = neg / pos if pos > 0 else 1.0

    params = {
        "objective": "binary",
        "metric": ["binary_logloss", "auc"],
        "num_leaves": 63,
        "learning_rate": 0.04,
        "n_estimators": 400,
        "subsample": 0.85,
        "colsample_bytree": 0.8,
        "min_child_samples": 10,
        "scale_pos_weight": scale_pos,
        "random_state": 42,
        "verbosity": -1,
        "n_jobs": -1,
    }

    callbacks = [lgb.early_stopping(30, verbose=False), lgb.log_evaluation(-1)]
    eval_set = [(X_val, y_val)] if X_val is not None else None

    model = lgb.LGBMClassifier(**params)
    model.fit(
        X_train, y_train,
        eval_set=eval_set,
        callbacks=callbacks,
    )

    metrics = evaluate_risk_scorer(model, X_val, y_val) if X_val is not None else {}
    return model, metrics


# ─── Evaluation ───────────────────────────────────────────────────────────────

def evaluate_risk_scorer(
    model: Any,
    X: np.ndarray,
    y: np.ndarray,
) -> Dict[str, float]:
    """Evaluate risk scorer metrics."""
    from sklearn.metrics import (
        roc_auc_score, average_precision_score,
        brier_score_loss, accuracy_score, f1_score,
    )

    y_prob = model.predict_proba(X)[:, 1]
    y_pred = (y_prob >= 0.5).astype(int)

    metrics = {
        "accuracy":   round(float(accuracy_score(y, y_pred)), 4),
        "f1":         round(float(f1_score(y, y_pred, zero_division=0)), 4),
        "roc_auc":    round(float(roc_auc_score(y, y_prob)), 4),
        "pr_auc":     round(float(average_precision_score(y, y_prob)), 4),
        "brier_score": round(float(brier_score_loss(y, y_prob)), 4),
    }
    logger.info(
        "Risk Scorer — AUC=%.4f  PR-AUC=%.4f  F1=%.4f  Brier=%.4f",
        metrics["roc_auc"], metrics["pr_auc"], metrics["f1"], metrics["brier_score"],
    )
    return metrics


# ─── ONNX export ──────────────────────────────────────────────────────────────

def export_to_onnx(
    model: Any,
    feature_names: list[str],
    output_path: str,
    opset_version: int = 17,
) -> str:
    """Export risk scorer to ONNX."""
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)

    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
        initial_type = [("float_input", FloatTensorType([None, len(feature_names)]))]
        onnx_model = convert_sklearn(model, initial_types=initial_type, target_opset=opset_version)
        meta = onnx_model.metadata_props.add()
        meta.key = "input_features"
        meta.value = json.dumps(feature_names)
        meta2 = onnx_model.metadata_props.add()
        meta2.key = "model_type"
        meta2.value = "risk_scorer"
        with open(p, "wb") as f:
            f.write(onnx_model.SerializeToString())
        logger.info("Exported risk scorer ONNX → %s", p)
        return str(p.resolve())
    except Exception as exc:
        logger.warning("ONNX export failed (%s) — saving joblib", exc)
        import joblib
        joblib_path = p.with_suffix(".joblib")
        joblib.dump({"model": model, "feature_names": feature_names}, joblib_path)
        return str(joblib_path.resolve())


# ─── CLI entrypoint ───────────────────────────────────────────────────────────

def main(
    data_path: Optional[str] = None,
    output_dir: str = "./models",
    n_samples: int = 15_000,
) -> Dict[str, Any]:
    """Train, evaluate, and export the risk scorer."""
    from .data_prep import generate_synthetic_dataset, load_transaction_dataset, split_dataset
    from .evaluate import generate_evaluation_report

    logger.info("=== Risk Scorer Training ===")

    if data_path:
        df = load_transaction_dataset(data_path)
    else:
        logger.info("Generating synthetic dataset (%d samples)", n_samples)
        df = generate_synthetic_dataset(n_samples=n_samples)

    train_df, val_df, test_df = split_dataset(df)

    # Use risk-focused features only
    def get_risk_matrix(d: pd.DataFrame):
        X = d[RISK_FEATURES].fillna(0.0).values.astype(np.float32)
        y = d[TARGET_COLUMN].values.astype(np.float32)
        return X, y

    X_train, y_train = get_risk_matrix(train_df)
    X_val, y_val = get_risk_matrix(val_df)
    X_test, y_test = get_risk_matrix(test_df)

    model, val_metrics = train_risk_scorer(X_train, y_train, X_val, y_val)
    test_metrics = evaluate_risk_scorer(model, X_test, y_test)
    onnx_path = export_to_onnx(model, RISK_FEATURES, f"{output_dir}/risk_scorer_v1.onnx")
    generate_evaluation_report(test_metrics, "risk_scorer", output_dir)

    return {
        "model": model,
        "val_metrics": val_metrics,
        "test_metrics": test_metrics,
        "onnx_path": onnx_path,
    }


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Train risk scorer model")
    parser.add_argument("--data-path", default=None)
    parser.add_argument("--output-dir", default="./models")
    parser.add_argument("--n-samples", type=int, default=15_000)
    args = parser.parse_args()
    result = main(args.data_path, args.output_dir, args.n_samples)
    print("\nRisk Scorer Training Complete:")
    print(json.dumps(result["test_metrics"], indent=2))
