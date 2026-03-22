"""
Isolation Forest anomaly detector training.

Detects statistical outliers in transaction patterns — useful for catching
novel fraud patterns not yet covered by rules or labeled data.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

from .data_prep import FEATURE_COLUMNS, TARGET_COLUMN, get_feature_matrix

logger = logging.getLogger(__name__)


# ─── Training ─────────────────────────────────────────────────────────────────

def train_anomaly_detector(
    X_train: np.ndarray,
    contamination: float = 0.05,
    n_estimators: int = 200,
    random_seed: int = 42,
) -> Pipeline:
    """Train an Isolation Forest anomaly detector.

    Trains on all data (unsupervised). Uses StandardScaler for normalisation
    to ensure features with large magnitudes don't dominate.

    Args:
        X_train: Feature matrix (n_samples, n_features).
        contamination: Expected fraction of anomalies in training data.
        n_estimators: Number of isolation trees.
        random_seed: Reproducibility seed.

    Returns:
        Fitted sklearn Pipeline (StandardScaler + IsolationForest).
    """
    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("iso_forest", IsolationForest(
            n_estimators=n_estimators,
            contamination=contamination,
            max_samples="auto",
            max_features=1.0,
            bootstrap=True,
            random_state=random_seed,
            n_jobs=-1,
        )),
    ])
    pipeline.fit(X_train)
    # Quick sanity check
    sample_scores = score_anomalies(pipeline, X_train[:500])
    logger.info(
        "Anomaly detector trained — sample score range: [%.4f, %.4f], mean=%.4f",
        float(sample_scores.min()), float(sample_scores.max()), float(sample_scores.mean()),
    )
    return pipeline


# ─── Scoring ──────────────────────────────────────────────────────────────────

def score_anomalies(pipeline: Pipeline, X: np.ndarray) -> np.ndarray:
    """Compute anomaly scores in [0, 1] range where 1 = most anomalous.

    Isolation Forest's decision_function returns negative values for
    anomalies. We re-map to [0, 1] via sigmoid-like transformation.

    Args:
        pipeline: Fitted Pipeline with IsolationForest as last step.
        X: Feature matrix (n_samples, n_features).

    Returns:
        Anomaly scores array, shape (n_samples,), range [0, 1].
    """
    # decision_function: more negative = more anomalous
    raw_scores: np.ndarray = pipeline.decision_function(X)
    # Map: score_0 (boundary) → 0.5, more negative → 1.0, more positive → 0.0
    # Using sigmoid: anomaly_score = sigmoid(-raw * 3)
    anomaly_scores = 1.0 / (1.0 + np.exp(raw_scores * 3.0))
    return anomaly_scores.astype(np.float32)


def evaluate_anomaly_detector(
    pipeline: Pipeline,
    X_test: np.ndarray,
    y_test: np.ndarray,
) -> Dict[str, float]:
    """Evaluate anomaly detector using fraud labels as ground truth.

    Args:
        pipeline: Fitted anomaly detection pipeline.
        X_test: Test feature matrix.
        y_test: True fraud labels (0/1).

    Returns:
        Dict with roc_auc, pr_auc, and detection rate at top-5/10%.
    """
    from sklearn.metrics import roc_auc_score, average_precision_score

    scores = score_anomalies(pipeline, X_test)
    metrics: Dict[str, float] = {}

    if len(np.unique(y_test)) > 1:
        metrics["roc_auc"] = round(float(roc_auc_score(y_test, scores)), 4)
        metrics["pr_auc"] = round(float(average_precision_score(y_test, scores)), 4)
    else:
        metrics["roc_auc"] = 0.0
        metrics["pr_auc"] = 0.0

    # Detection rate: what fraction of fraud in top-5% anomaly scores?
    threshold_5pct = float(np.percentile(scores, 95))
    flagged_5pct = scores >= threshold_5pct
    if y_test.sum() > 0:
        metrics["fraud_detection_rate_top5pct"] = round(
            float((flagged_5pct & (y_test == 1)).sum() / y_test.sum()), 4
        )
    threshold_10pct = float(np.percentile(scores, 90))
    flagged_10pct = scores >= threshold_10pct
    if y_test.sum() > 0:
        metrics["fraud_detection_rate_top10pct"] = round(
            float((flagged_10pct & (y_test == 1)).sum() / y_test.sum()), 4
        )

    logger.info(
        "Anomaly metrics — ROC-AUC=%.4f  PR-AUC=%.4f  DetRate@5%%=%.4f",
        metrics.get("roc_auc", 0), metrics.get("pr_auc", 0),
        metrics.get("fraud_detection_rate_top5pct", 0),
    )
    return metrics


# ─── ONNX export ──────────────────────────────────────────────────────────────

def export_to_onnx(
    pipeline: Pipeline,
    feature_names: list[str],
    output_path: str,
    opset_version: int = 17,
) -> str:
    """Export the anomaly detection sklearn Pipeline to ONNX.

    Args:
        pipeline: Fitted sklearn Pipeline.
        feature_names: Feature name list for metadata.
        output_path: Destination .onnx file path.
        opset_version: ONNX opset version.

    Returns:
        Absolute path to written ONNX file.
    """
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)

    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
        initial_type = [("float_input", FloatTensorType([None, len(feature_names)]))]
        onnx_model = convert_sklearn(pipeline, initial_types=initial_type, target_opset=opset_version)
        # Metadata
        meta = onnx_model.metadata_props.add()
        meta.key = "input_features"
        meta.value = json.dumps(feature_names)
        meta2 = onnx_model.metadata_props.add()
        meta2.key = "model_type"
        meta2.value = "anomaly_detector"
        with open(p, "wb") as f:
            f.write(onnx_model.SerializeToString())
        logger.info("Exported anomaly detector ONNX → %s", p)
        return str(p.resolve())
    except ImportError:
        logger.warning("skl2onnx not available — saving as joblib")
        import joblib
        joblib_path = p.with_suffix(".joblib")
        joblib.dump({"model": pipeline, "feature_names": feature_names}, joblib_path)
        return str(joblib_path.resolve())


# ─── CLI entrypoint ───────────────────────────────────────────────────────────

def main(
    data_path: Optional[str] = None,
    output_dir: str = "./models",
    n_samples: int = 15_000,
) -> Dict[str, Any]:
    """Train, evaluate, and export the anomaly detector."""
    from .data_prep import generate_synthetic_dataset, load_transaction_dataset, split_dataset
    from .evaluate import generate_evaluation_report

    logger.info("=== Anomaly Detector Training ===")

    if data_path:
        df = load_transaction_dataset(data_path)
    else:
        logger.info("Generating synthetic dataset (%d samples)", n_samples)
        df = generate_synthetic_dataset(n_samples=n_samples)

    train_df, val_df, test_df = split_dataset(df)
    X_train, y_train = get_feature_matrix(train_df)
    X_val, y_val = get_feature_matrix(val_df)
    X_test, y_test = get_feature_matrix(test_df)

    # Train on all non-test data (unsupervised — no labels needed)
    X_unsup = np.vstack([X_train, X_val])
    pipeline = train_anomaly_detector(X_unsup)

    test_metrics = evaluate_anomaly_detector(pipeline, X_test, y_test)
    onnx_path = export_to_onnx(pipeline, FEATURE_COLUMNS, f"{output_dir}/anomaly_detector_v1.onnx")
    generate_evaluation_report(test_metrics, "anomaly_detector", output_dir)

    return {
        "model": pipeline,
        "test_metrics": test_metrics,
        "onnx_path": onnx_path,
    }


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Train Isolation Forest anomaly detector")
    parser.add_argument("--data-path", default=None)
    parser.add_argument("--output-dir", default="./models")
    parser.add_argument("--n-samples", type=int, default=15_000)
    args = parser.parse_args()
    result = main(args.data_path, args.output_dir, args.n_samples)
    print("\nAnomaly Detector Training Complete:")
    print(json.dumps(result["test_metrics"], indent=2))
