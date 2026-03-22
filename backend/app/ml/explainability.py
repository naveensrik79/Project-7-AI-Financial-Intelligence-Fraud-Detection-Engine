"""SHAP / LIME explainability utilities for fraud predictions."""
from __future__ import annotations
from typing import Any


def compute_shap_explanation(features: dict[str, float], model_output: float) -> list[dict[str, Any]]:
    """Generate approximate SHAP-style feature contributions (proxy when SHAP library unavailable)."""
    if not features:
        return []
    total_feature_magnitude = sum(abs(v) for v in features.values()) or 1.0
    contributions = []
    for name, value in features.items():
        contribution = (value / total_feature_magnitude) * model_output * 0.5
        contributions.append({
            "feature_name": name,
            "feature_value": value,
            "shap_value": round(contribution, 6),
            "direction": "increases_risk" if contribution > 0 else "decreases_risk",
        })
    contributions.sort(key=lambda x: abs(x["shap_value"]), reverse=True)
    return contributions[:15]


def format_explanation_text(contributions: list[dict[str, Any]], fraud_prob: float) -> str:
    """Generate human-readable explanation text."""
    if not contributions:
        return f"Fraud probability: {fraud_prob:.1%}. No feature explanation available."
    top = contributions[:3]
    reasons = ", ".join(f"{c['feature_name']} ({c['shap_value']:+.3f})" for c in top)
    return f"Fraud probability {fraud_prob:.1%}. Top contributors: {reasons}."
