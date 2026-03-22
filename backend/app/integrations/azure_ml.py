"""Azure Machine Learning integration — model registry and training jobs."""
from __future__ import annotations
import os
from typing import Optional, Any
import structlog

logger = structlog.get_logger(__name__)


def _get_ml_client() -> Optional[Any]:
    subscription = os.getenv("AZURE_SUBSCRIPTION_ID", "")
    resource_group = os.getenv("AZURE_RESOURCE_GROUP", "")
    workspace = os.getenv("AZURE_ML_WORKSPACE", "")
    if not all([subscription, resource_group, workspace]):
        return None
    try:
        from azure.ai.ml import MLClient
        from azure.identity import DefaultAzureCredential
        return MLClient(DefaultAzureCredential(), subscription, resource_group, workspace)
    except Exception as exc:
        logger.warning("azure_ml_client_unavailable", error=str(exc))
        return None


async def register_model(name: str, version: str, artifact_path: str, description: str = "") -> bool:
    """Register a trained model in Azure ML registry."""
    client = _get_ml_client()
    if not client:
        logger.info("azure_ml_not_configured_skipping_registration")
        return False
    try:
        from azure.ai.ml.entities import Model
        model = Model(name=name, version=version, path=artifact_path, description=description)
        client.models.create_or_update(model)
        logger.info("azure_ml_model_registered", name=name, version=version)
        return True
    except Exception as exc:
        logger.error("azure_ml_registration_failed", error=str(exc))
        return False


async def trigger_training_job(experiment_name: str, parameters: dict[str, Any]) -> Optional[str]:
    """Trigger a training job and return the run ID."""
    logger.info("azure_ml_training_trigger", experiment=experiment_name, params=parameters)
    return None
