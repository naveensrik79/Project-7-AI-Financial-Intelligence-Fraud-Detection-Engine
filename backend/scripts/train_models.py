#!/usr/bin/env python3
"""
FinShield AI — Master ML Training Orchestrator
================================================

Trains, evaluates, and exports all ML models to ONNX format.

Usage:
    python -m scripts.train_models                            # train all (synthetic data)
    python -m scripts.train_models --data-path ./finshield.db  # use real DB
    python -m scripts.train_models --model-types fraud anomaly # specific models
    python -m scripts.train_models --output-dir ./ml_artifacts --n-samples 25000

Output structure:
    {output_dir}/
    ├── models/
    │   ├── fraud_classifier_v1.onnx
    │   ├── anomaly_detector_v1.onnx
    │   └── risk_scorer_v1.onnx
    ├── metrics/
    │   ├── fraud_classifier_metrics.json
    │   ├── anomaly_detector_metrics.json
    │   └── risk_scorer_metrics.json
    └── training_summary.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

# ─── Configure logging ────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("train_models")

# ─── Add project root to path ────────────────────────────────────────────────

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _print_separator(char: str = "─", width: int = 70) -> None:
    print(char * width)


def _print_metrics_table(model_name: str, metrics: Dict[str, float]) -> None:
    """Pretty-print a metrics dict as a table."""
    _print_separator()
    print(f"  📊  {model_name.upper().replace('_', ' ')} — Test Metrics")
    _print_separator()
    key_metrics = ["accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
                   "brier_score", "roc_auc", "fraud_detection_rate_top5pct"]
    printed = set()
    for k in key_metrics:
        if k in metrics and k not in printed:
            bar_val = metrics[k] if metrics[k] <= 1.0 else metrics[k] / 100
            bar_len = int(bar_val * 30)
            bar = "█" * bar_len + "░" * (30 - bar_len)
            print(f"  {k:<38} {metrics[k]:.4f}  [{bar}]")
            printed.add(k)
    for k, v in metrics.items():
        if k not in printed and isinstance(v, (int, float)):
            print(f"  {k:<38} {v}")
    _print_separator()


# ─── Individual model runners ─────────────────────────────────────────────────

def run_fraud_classifier(
    data_path: Optional[str],
    output_dir: str,
    n_samples: int,
) -> Dict:
    from app.ml.training.train_fraud_model import main as train_main
    logger.info("Starting fraud classifier training...")
    t0 = time.perf_counter()
    result = train_main(data_path=data_path, output_dir=output_dir, n_samples=n_samples)
    elapsed = time.perf_counter() - t0
    result["elapsed_seconds"] = round(elapsed, 1)
    _print_metrics_table("fraud_classifier", result.get("test_metrics", {}))
    logger.info("✓ Fraud classifier done in %.1fs → %s", elapsed, result.get("onnx_path", "N/A"))
    return result


def run_anomaly_detector(
    data_path: Optional[str],
    output_dir: str,
    n_samples: int,
) -> Dict:
    from app.ml.training.train_anomaly_model import main as train_main
    logger.info("Starting anomaly detector training...")
    t0 = time.perf_counter()
    result = train_main(data_path=data_path, output_dir=output_dir, n_samples=n_samples)
    elapsed = time.perf_counter() - t0
    result["elapsed_seconds"] = round(elapsed, 1)
    _print_metrics_table("anomaly_detector", result.get("test_metrics", {}))
    logger.info("✓ Anomaly detector done in %.1fs → %s", elapsed, result.get("onnx_path", "N/A"))
    return result


def run_risk_scorer(
    data_path: Optional[str],
    output_dir: str,
    n_samples: int,
) -> Dict:
    from app.ml.training.train_risk_model import main as train_main
    logger.info("Starting risk scorer training...")
    t0 = time.perf_counter()
    result = train_main(data_path=data_path, output_dir=output_dir, n_samples=n_samples)
    elapsed = time.perf_counter() - t0
    result["elapsed_seconds"] = round(elapsed, 1)
    _print_metrics_table("risk_scorer", result.get("test_metrics", {}))
    logger.info("✓ Risk scorer done in %.1fs → %s", elapsed, result.get("onnx_path", "N/A"))
    return result


# ─── Orchestrator ─────────────────────────────────────────────────────────────

RUNNERS = {
    "fraud":   run_fraud_classifier,
    "anomaly": run_anomaly_detector,
    "risk":    run_risk_scorer,
}


def orchestrate(
    model_types: List[str],
    data_path: Optional[str],
    output_dir: str,
    n_samples: int,
) -> Dict:
    """Run selected model trainers and produce a combined summary.

    Args:
        model_types: List of model keys: "fraud", "anomaly", "risk".
        data_path: Path to SQLite DB or parquet file, or None for synthetic.
        output_dir: Root directory for model artifacts and metrics.
        n_samples: Synthetic sample count if no data_path.

    Returns:
        Summary dict with per-model results.
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    print()
    _print_separator("═")
    print("  🛡️  FinShield AI — ML Training Pipeline")
    print(f"  Models  : {', '.join(model_types)}")
    print(f"  Data    : {data_path or 'synthetic (' + str(n_samples) + ' samples)'}")
    print(f"  Output  : {output_dir}")
    _print_separator("═")
    print()

    summary: Dict = {
        "data_source": data_path or "synthetic",
        "n_samples": n_samples,
        "output_dir": output_dir,
        "models": {},
    }

    total_t0 = time.perf_counter()
    errors: List[str] = []

    for key in model_types:
        if key not in RUNNERS:
            logger.warning("Unknown model type: %s — skipping", key)
            continue
        try:
            result = RUNNERS[key](data_path, output_dir, n_samples)
            summary["models"][key] = {
                "status": "success",
                "test_metrics": result.get("test_metrics", {}),
                "onnx_path": result.get("onnx_path"),
                "elapsed_seconds": result.get("elapsed_seconds"),
            }
        except Exception as exc:
            logger.error("Training failed for %s: %s", key, exc, exc_info=True)
            errors.append(f"{key}: {exc}")
            summary["models"][key] = {"status": "failed", "error": str(exc)}

    total_elapsed = round(time.perf_counter() - total_t0, 1)
    summary["total_elapsed_seconds"] = total_elapsed
    summary["errors"] = errors

    # Write combined summary
    summary_path = Path(output_dir) / "training_summary.json"
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2, default=str)

    # Final report
    print()
    _print_separator("═")
    print(f"  ✅  Training complete in {total_elapsed}s")
    print(f"  Summary → {summary_path}")
    if errors:
        print(f"  ⚠️  {len(errors)} error(s):")
        for e in errors:
            print(f"     • {e}")
    _print_separator("═")

    # Print concise metric table for all models
    print("\n  FINAL RESULTS:")
    print(f"  {'MODEL':<25} {'F1':>7}  {'ROC-AUC':>9}  {'PR-AUC':>8}  {'STATUS':>8}")
    _print_separator()
    for mtype, mdata in summary["models"].items():
        if mdata["status"] == "success":
            m = mdata.get("test_metrics", {})
            print(f"  {mtype:<25} {m.get('f1', '-'):>7}  {m.get('roc_auc', '-'):>9}  {m.get('pr_auc', '-'):>8}  {'✓':>8}")
        else:
            print(f"  {mtype:<25} {'—':>7}  {'—':>9}  {'—':>8}  {'✗ FAIL':>8}")
    _print_separator()
    print()

    return summary


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FinShield AI — Train all ML models",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--model-types", nargs="+",
        choices=["fraud", "anomaly", "risk", "all"],
        default=["all"],
        help="Which models to train (default: all)",
    )
    parser.add_argument(
        "--data-path", default=None,
        help="Path to SQLite .db or .parquet dataset file (default: generate synthetic)",
    )
    parser.add_argument(
        "--output-dir", default="./ml_artifacts",
        help="Root output directory for models & metrics (default: ./ml_artifacts)",
    )
    parser.add_argument(
        "--n-samples", type=int, default=15_000,
        help="Number of synthetic samples to generate if no --data-path (default: 15000)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    model_types: List[str] = (
        list(RUNNERS.keys())
        if "all" in args.model_types
        else [t for t in args.model_types if t != "all"]
    )

    summary = orchestrate(
        model_types=model_types,
        data_path=args.data_path,
        output_dir=args.output_dir,
        n_samples=args.n_samples,
    )

    # Exit with error code if any model failed
    failures = [k for k, v in summary["models"].items() if v["status"] == "failed"]
    if failures:
        logger.error("Failed models: %s", ", ".join(failures))
        sys.exit(1)


if __name__ == "__main__":
    main()
