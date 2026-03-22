"""
Evaluation utilities for FinShield AI ML models.

Provides metric computation, report generation, and optional matplotlib plots.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

logger = logging.getLogger(__name__)


# ─── Comprehensive metrics ────────────────────────────────────────────────────

def compute_all_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_prob: Optional[np.ndarray] = None,
) -> Dict[str, float]:
    """Compute a comprehensive set of binary classification metrics.

    Args:
        y_true: Ground truth labels (0/1).
        y_pred: Predicted binary labels.
        y_prob: Predicted probabilities for positive class (for AUC metrics).

    Returns:
        Dict of metric_name → float value.
    """
    from sklearn.metrics import (
        accuracy_score, balanced_accuracy_score,
        precision_score, recall_score, f1_score,
        roc_auc_score, average_precision_score,
        confusion_matrix, matthews_corrcoef,
    )
    try:
        from sklearn.metrics import brier_score_loss
    except ImportError:
        brier_score_loss = None

    m: Dict[str, float] = {
        "accuracy":          round(float(accuracy_score(y_true, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        "precision":         round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall":            round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1":                round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "mcc":               round(float(matthews_corrcoef(y_true, y_pred)), 4),
    }

    cm = confusion_matrix(y_true, y_pred)
    if cm.shape == (2, 2):
        tn, fp, fn, tp = cm.ravel()
        m["true_negatives"]  = int(tn)
        m["false_positives"] = int(fp)
        m["false_negatives"] = int(fn)
        m["true_positives"]  = int(tp)
        m["false_positive_rate"] = round(float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0, 4)
        m["false_negative_rate"] = round(float(fn / (fn + tp)) if (fn + tp) > 0 else 0.0, 4)

    if y_prob is not None and len(np.unique(y_true)) > 1:
        m["roc_auc"] = round(float(roc_auc_score(y_true, y_prob)), 4)
        m["pr_auc"]  = round(float(average_precision_score(y_true, y_prob)), 4)
        if brier_score_loss:
            m["brier_score"] = round(float(brier_score_loss(y_true, y_prob)), 4)

    return m


# ─── Report generation ────────────────────────────────────────────────────────

def generate_evaluation_report(
    metrics: Dict[str, float],
    model_name: str,
    output_dir: str,
) -> str:
    """Save metrics to a JSON report file.

    Args:
        metrics: Dict of metric name → value.
        model_name: Name used in filename (e.g. "fraud_classifier").
        output_dir: Directory to write reports into.

    Returns:
        Path to written report file.
    """
    out = Path(output_dir) / "metrics"
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / f"{model_name}_metrics.json"

    report = {
        "model_name": model_name,
        "metrics": metrics,
        "n_metrics": len(metrics),
    }
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    logger.info("Saved evaluation report → %s", report_path)
    return str(report_path)


def load_evaluation_report(model_name: str, output_dir: str) -> Dict[str, Any]:
    """Load a previously saved evaluation report."""
    path = Path(output_dir) / "metrics" / f"{model_name}_metrics.json"
    with open(path) as f:
        return json.load(f)


# ─── Optional matplotlib plots ───────────────────────────────────────────────

def plot_roc_curve(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    title: str = "ROC Curve",
    save_path: Optional[str] = None,
) -> None:
    """Plot ROC curve. Requires matplotlib.

    Args:
        y_true: Ground truth labels.
        y_prob: Predicted probabilities.
        title: Plot title.
        save_path: If given, saves figure to this path instead of showing.
    """
    try:
        import matplotlib.pyplot as plt
        from sklearn.metrics import roc_curve, auc
    except ImportError:
        logger.warning("matplotlib not installed — skipping ROC plot")
        return

    fpr, tpr, _ = roc_curve(y_true, y_prob)
    roc_auc = auc(fpr, tpr)

    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot(fpr, tpr, color="#6366f1", lw=2, label=f"ROC AUC = {roc_auc:.4f}")
    ax.plot([0, 1], [0, 1], color="#9ca3af", lw=1, linestyle="--", label="Random")
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title(title)
    ax.legend(loc="lower right")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
        logger.info("Saved ROC curve → %s", save_path)
    else:
        plt.show()
    plt.close(fig)


def plot_confusion_matrix(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    labels: List[str] = ["Legit", "Fraud"],
    save_path: Optional[str] = None,
) -> None:
    """Plot confusion matrix heatmap."""
    try:
        import matplotlib.pyplot as plt
        from sklearn.metrics import confusion_matrix
        import matplotlib.colors as mcolors
    except ImportError:
        logger.warning("matplotlib not installed — skipping confusion matrix plot")
        return

    cm = confusion_matrix(y_true, y_pred)
    fig, ax = plt.subplots(figsize=(5, 4))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues")
    fig.colorbar(im, ax=ax)
    ax.set(
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
        ylabel="True label",
        xlabel="Predicted label",
        title="Confusion Matrix",
    )
    thresh = cm.max() / 2.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(j, i, format(cm[i, j], "d"),
                    ha="center", va="center",
                    color="white" if cm[i, j] > thresh else "black")
    fig.tight_layout()
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
        logger.info("Saved confusion matrix → %s", save_path)
    else:
        plt.show()
    plt.close(fig)


def plot_feature_importance(
    feature_names: List[str],
    importances: np.ndarray,
    top_n: int = 20,
    title: str = "Feature Importance",
    save_path: Optional[str] = None,
) -> None:
    """Plot top-N feature importances as horizontal bar chart."""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        logger.warning("matplotlib not installed — skipping feature importance plot")
        return

    indices = np.argsort(importances)[-top_n:]
    fig, ax = plt.subplots(figsize=(8, max(4, top_n * 0.3)))
    bars = ax.barh(
        [feature_names[i] for i in indices],
        importances[indices],
        color="#6366f1", alpha=0.85,
    )
    ax.set_xlabel("Importance Score")
    ax.set_title(title)
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
        logger.info("Saved feature importance plot → %s", save_path)
    else:
        plt.show()
    plt.close(fig)


def plot_precision_recall_curve(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    title: str = "Precision-Recall Curve",
    save_path: Optional[str] = None,
) -> None:
    """Plot Precision-Recall curve (more informative for imbalanced datasets)."""
    try:
        import matplotlib.pyplot as plt
        from sklearn.metrics import precision_recall_curve, average_precision_score
    except ImportError:
        logger.warning("matplotlib not installed — skipping PR curve plot")
        return

    precision, recall, _ = precision_recall_curve(y_true, y_prob)
    ap = average_precision_score(y_true, y_prob)
    baseline = y_true.mean()

    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot(recall, precision, color="#10b981", lw=2, label=f"AP = {ap:.4f}")
    ax.axhline(y=baseline, color="#9ca3af", lw=1, linestyle="--",
               label=f"Random baseline ({baseline:.3f})")
    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")
    ax.set_title(title)
    ax.legend(loc="upper right")
    ax.grid(alpha=0.3)
    ax.set_xlim([0, 1])
    ax.set_ylim([0, 1.05])
    fig.tight_layout()
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
        logger.info("Saved PR curve → %s", save_path)
    else:
        plt.show()
    plt.close(fig)
