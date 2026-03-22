"""ML inference pipeline — orchestrates feature engineering → model inference → scoring."""
from __future__ import annotations
from typing import Any, Optional
import structlog

logger = structlog.get_logger(__name__)


async def run_inference_pipeline(session: Any, tx: Any, entity: Any) -> dict[str, Any]:
    """Full ML pipeline: features → models → composite score."""
    from app.ml.feature_engineering import build_feature_vector
    from app.ml.onnx_inference import OnnxFraudInferenceService
    from app.models.ml_model import MLModel, MLModelStatus, MLModelType
    from sqlalchemy import select

    result: dict[str, Any] = {
        "fraud_probability": 0.5,
        "anomaly_score": 0.0,
        "risk_score": 0.5,
        "features": {},
        "top_features": [],
        "model_versions": {},
    }

    try:
        features_res = await build_feature_vector(session=session, tx=tx, entity=entity)
        result["features"] = features_res.features

        for model_type in [MLModelType.fraud_classifier, MLModelType.anomaly_detector, MLModelType.risk_scorer]:
            model = await session.scalar(
                select(MLModel)
                .where(MLModel.status == MLModelStatus.active)
                .where(MLModel.model_type == model_type)
                .limit(1)
            )
            if model is None:
                continue
            inference = await OnnxFraudInferenceService.try_infer(
                session=session, tx=tx, entity=entity, model=model
            )
            prob = inference.fraud_probability if inference else 0.5
            key = model_type.value if hasattr(model_type, "value") else str(model_type)
            result["model_versions"][key] = model.version
            if model_type == MLModelType.fraud_classifier:
                result["fraud_probability"] = prob
            elif model_type == MLModelType.anomaly_detector:
                result["anomaly_score"] = prob
            elif model_type == MLModelType.risk_scorer:
                result["risk_score"] = prob
            if inference and inference.top_features:
                result["top_features"] = [
                    {"feature": f.feature_name, "shap": f.shap_value} for f in inference.top_features
                ]
    except Exception as exc:
        logger.warning("ml_pipeline_failed", error=str(exc))

    return result
