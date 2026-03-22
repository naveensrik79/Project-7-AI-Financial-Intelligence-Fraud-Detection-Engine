from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entity import Entity
from app.models.ml_model import MLModel, MLModelType
from app.models.transaction import Transaction

from app.ml.feature_engineering import FeatureEngineeringResult, build_feature_vector

logger = logging.getLogger(__name__)

try:
    import onnxruntime  # type: ignore
except Exception:  # pragma: no cover
    onnxruntime = None

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    np = None


@dataclass(frozen=True)
class InferenceTopFeature:
    name: str
    value: float
    delta_probability: float


@dataclass(frozen=True)
class OnnxInferenceResult:
    model_id: str
    model_version: str
    model_type: str
    fraud_probability: float
    top_features: List[InferenceTopFeature]
    explanation_method: str
    shap_feature_keys: List[str] | None = None
    shap_values: List[float] | None = None
    raw_output: Any = None


def _enum_value(v: Any) -> Any:
    return getattr(v, "value", v)


def _resolve_artifact_path(artifact_path: str) -> Path | None:
    if not artifact_path:
        return None

    artifact = Path(str(artifact_path))

    # If it's an absolute path and exists, use it.
    if artifact.is_absolute():
        return artifact if artifact.exists() else None

    # 1) Local resolution (ML_MODEL_PATH + common DB path prefixes)
    base_dir = os.getenv("ML_MODEL_PATH", "") or str(Path(__file__).resolve().parent / "models")
    candidates: list[Path] = []

    # a) Direct under base_dir
    candidates.append(Path(base_dir) / artifact)

    # b) Common DB prefix: "ml-models/<file>" while ML_MODEL_PATH points to ".../app/ml/models"
    if str(artifact_path).startswith("ml-models/"):
        stripped = str(artifact_path).split("ml-models/", 1)[1]
        if stripped:
            candidates.append(Path(base_dir) / stripped)

    # c) Basename under base_dir
    candidates.append(Path(base_dir) / artifact.name)

    for c in candidates:
        if c.exists() and c.is_file():
            return c

    # 2) Local cache (downloaded artifacts)
    cache_dir = (
        Path(os.getenv("ML_ONNX_CACHE_DIR", "")).expanduser()
        if os.getenv("ML_ONNX_CACHE_DIR")
        else (Path(__file__).resolve().parent / "models_cache")
    )

    if "/" in str(artifact_path).strip("/"):
        # Treat "container/blob_name" style as cache path.
        try:
            container, blob_name = str(artifact_path).strip("/").split("/", 1)
            cached = cache_dir / container / blob_name
            if cached.exists() and cached.is_file():
                return cached
        except Exception:
            pass
    else:
        cached = cache_dir / "ml-models" / artifact.name
        if cached.exists() and cached.is_file():
            return cached

    return None


def _ordered_feature_values(features: Dict[str, float], input_features: Sequence[str]) -> List[float]:
    # Convert features into the exact schema order expected by the ONNX model.
    out: List[float] = []
    for k in input_features:
        out.append(float(features.get(k, 0.0)))
    return out


def _interpret_fraud_probability(output: Any) -> float:
    """
    Attempt to interpret ONNX model output as a probability in [0,1].
    This is heuristic and depends on the model's training/export.
    """
    # Expected common patterns:
    # - scalar probability (shape [1] or [1,1])
    # - two-class logits/probabilities (shape [1,2])
    if output is None:
        return 0.0

    # onnxruntime returns list[np.ndarray]
    if isinstance(output, (list, tuple)) and output:
        output = output[0]

    # Convert to flat list.
    if np is not None and isinstance(output, np.ndarray):
        arr = output.flatten().tolist()
    else:
        try:
            arr = list(output)  # type: ignore[arg-type]
        except Exception:
            arr = [float(output)]  # type: ignore[arg-type]

    if not arr:
        return 0.0

    if len(arr) == 1:
        return float(arr[0])

    # Assume class-1 is fraud probability.
    # If values already look like probabilities, clamp.
    if len(arr) >= 2:
        val = float(arr[1])
        if 0.0 <= val <= 1.0:
            return max(0.0, min(1.0, val))
        # Treat logits: apply sigmoid-like mapping as a fallback.
        return max(0.0, min(1.0, 1.0 / (1.0 + pow(2.718281828, -val))))

    return float(arr[0])


class OnnxFraudInferenceService:
    _session_cache: Dict[str, Any] = {}

    @classmethod
    def _permutation_top_features(
        cls,
        *,
        sess: Any,
        input_name: str,
        base_prob: float,
        features_res: FeatureEngineeringResult,
        input_features: List[str],
        input_tensor_base: Any,
        candidate_keys: List[str],
        np_module: Any,
        top_k: int,
    ) -> List[InferenceTopFeature]:
        """
        Best-effort permutation/sensitivity importance fallback.

        This does not require SHAP; it is used when SHAP cannot be computed.
        """
        top_features: List[InferenceTopFeature] = []
        # Work on a copy so we don't mutate feature engineering output.
        mutable_features = dict(features_res.features)
        for k in candidate_keys:
            original = float(mutable_features.get(k, 0.0))
            mutable_features[k] = 0.0
            perturbed_vec = _ordered_feature_values(mutable_features, input_features)
            if np_module is not None:
                perturbed_tensor = np_module.array([perturbed_vec], dtype=np_module.float32)
            else:
                perturbed_tensor = [perturbed_vec]
            pert_out = sess.run(None, {input_name: perturbed_tensor})
            pert_prob = _interpret_fraud_probability(pert_out)
            delta = float(base_prob - pert_prob)
            mutable_features[k] = original
            top_features.append(InferenceTopFeature(name=k, value=original, delta_probability=delta))

        top_features.sort(key=lambda x: abs(x.delta_probability), reverse=True)
        return top_features[:top_k]

    @classmethod
    def _get_active_models(cls, session: AsyncSession) -> None:
        # left as a placeholder: model discovery is done in process_ingest layer
        return None

    @classmethod
    async def try_infer(
        cls,
        *,
        session: AsyncSession,
        tx: Transaction,
        entity: Entity,
        model: MLModel,
        features_res: FeatureEngineeringResult | None = None,
        compute_top_features: bool = False,
        top_k: int = 10,
    ) -> OnnxInferenceResult | None:
        if onnxruntime is None:
            return None

        artifact_file = _resolve_artifact_path(model.artifact_path)
        if artifact_file is None:
            # Attempt runtime download from Azure Blob (F2.9).
            connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip()
            if not connection_string:
                return None
            try:
                from app.ml.blob_artifact_loader import ensure_blob_cached

                artifact_file = await ensure_blob_cached(
                    artifact_path=model.artifact_path,
                    connection_string=connection_string,
                )
            except Exception:
                logger.exception("Blob download failed for model artifact=%s", model.artifact_path)
                return None

            if artifact_file is None:
                return None

        input_features: List[str] = []
        if isinstance(model.parameters, dict) and model.parameters.get("input_features"):
            input_features = list(model.parameters["input_features"])
        else:
            # Fallback: build a large default schema (sorted keys will be mapped).
            # We will reconcile using feature_order from feature engineering.
            input_features = []

        if features_res is None:
            features_res = await build_feature_vector(session=session, tx=tx, entity=entity)

        # If the model declared input_features, enforce schema order.
        # Otherwise, use the feature_order from our feature layer.
        if input_features:
            expected_len = len(input_features)
            if expected_len != len(set(input_features)):
                # Duplicate feature names in schema - treat as mismatch.
                return None
            vector = _ordered_feature_values(features_res.features, input_features)
        else:
            # Default ordering.
            vector = [float(features_res.features[k]) for k in features_res.feature_order]
            input_features = list(features_res.feature_order)

        # Validate length matches ONNX input.
        if model.id is None:
            return None

        cache_key = str(model.id)
        if cache_key not in cls._session_cache:
            cls._session_cache[cache_key] = onnxruntime.InferenceSession(str(artifact_file), providers=["CPUExecutionProvider"])

        sess = cls._session_cache[cache_key]
        onnx_input = sess.get_inputs()[0]
        expected_shape = getattr(onnx_input, "shape", None)
        # expected_shape might contain None for batch dim.
        if expected_shape and len(expected_shape) >= 2:
            exp_vec = expected_shape[1]
            if isinstance(exp_vec, int) and exp_vec != len(vector):
                # Mismatch => fallback to stored fraud_score
                logger.info("ONNX feature vector mismatch; expected=%s got=%s", exp_vec, len(vector))
                return None

        if np is not None:
            input_tensor = np.array([vector], dtype=np.float32)
        else:
            input_tensor = [vector]

        input_name = onnx_input.name
        outputs = sess.run(None, {input_name: input_tensor})
        fraud_prob = _interpret_fraud_probability(outputs)

        explanation_method = "permutation"
        shap_feature_keys: List[str] | None = None
        shap_values: List[float] | None = None
        top_features: List[InferenceTopFeature] = []

        if compute_top_features:
            candidate_keys = input_features[: min(len(input_features), max(top_k * 2, 10))]
            base_prob = fraud_prob
            approx_top: List[InferenceTopFeature] = []
            # 1) Permutation fallback (also used to choose reduced feature subset for SHAP).
            try:
                approx_top = cls._permutation_top_features(
                    sess=sess,
                    input_name=input_name,
                    base_prob=base_prob,
                    features_res=features_res,
                    input_features=input_features,
                    input_tensor_base=input_tensor,
                    candidate_keys=candidate_keys,
                    np_module=np,
                    top_k=min(len(candidate_keys), max(top_k * 2, 10)),
                )
                top_features = approx_top[:top_k]
            except Exception:
                top_features = []

            # 2) True SHAP, if requested and shap is available.
            try:
                import shap  # type: ignore

                if np is None:
                    raise RuntimeError("numpy is required for SHAP")

                # Use the most sensitive permutation features as the reduced SHAP space.
                reduced_keys = [f.name for f in approx_top][: min(len(approx_top), 20)]
                if not reduced_keys:
                    raise RuntimeError("No reduced features available for SHAP")

                feature_index = {k: i for i, k in enumerate(input_features)}
                reduced_positions = [feature_index[k] for k in reduced_keys if k in feature_index]

                instance_full_vec = list(vector)
                instance_reduced = [instance_full_vec[pos] for pos in reduced_positions]

                # Background dataset: small and bounded for latency.
                # We build background vectors in engineered-feature space.
                background_tx_count = int(os.getenv("SHAP_BACKGROUND_TX_COUNT", "8"))
                max_evals = int(os.getenv("SHAP_MAX_EVALS", "50"))

                q_bg = (
                    select(Transaction)
                    .where(Transaction.source_entity_id == entity.id)
                    .where(Transaction.id != tx.id)
                    .where(Transaction.processed_at.isnot(None))
                    .order_by(Transaction.processed_at.desc())
                    .limit(background_tx_count)
                )
                bg_txs = (await session.execute(q_bg)).scalars().all()

                background_reduced: list[list[float]] = []
                for bg_tx in bg_txs:
                    bg_features = await build_feature_vector(session=session, tx=bg_tx, entity=entity)
                    background_reduced.append([float(bg_features.features.get(k, 0.0)) for k in reduced_keys])

                if not background_reduced:
                    raise RuntimeError("Empty SHAP background dataset")

                background_matrix = np.array(background_reduced, dtype=np.float32)

                # Prediction function for SHAP in reduced feature space.
                def _predict_from_reduced(reduced_x: Any) -> Any:
                    arr2d = np.atleast_2d(reduced_x).astype(np.float32)
                    probs: list[float] = []
                    for row in arr2d:
                        full_vec = list(instance_full_vec)
                        for j, pos in enumerate(reduced_positions):
                            full_vec[pos] = float(row[j])
                        x_tensor = np.array([full_vec], dtype=np.float32)
                        out = sess.run(None, {input_name: x_tensor})
                        probs.append(_interpret_fraud_probability(out))
                    return np.array(probs, dtype=np.float32)

                explainer = shap.KernelExplainer(_predict_from_reduced, background_matrix)
                shap_out = explainer.shap_values(np.array(instance_reduced, dtype=np.float32), nsamples=max_evals)

                # Handle binary outputs: shap may return list-of-arrays.
                if isinstance(shap_out, list):
                    # Use last output for fraud-prob style.
                    sv = shap_out[-1]
                else:
                    sv = shap_out

                # sv should be shape (n_samples, n_features) or (n_features,)
                sv_arr = np.array(sv)
                if sv_arr.ndim == 1:
                    sv_instance = sv_arr
                else:
                    sv_instance = sv_arr[0]

                shap_feature_keys = list(reduced_keys)
                shap_values = [float(x) for x in sv_instance.tolist()]

                # Top-k by absolute SHAP impact.
                order = list(np.argsort(np.abs(sv_instance))[::-1][:top_k])
                top_features = [
                    InferenceTopFeature(
                        name=shap_feature_keys[i],
                        value=float(features_res.features.get(shap_feature_keys[i], 0.0)),
                        delta_probability=float(sv_instance[i]),
                    )
                    for i in order
                ]

                explanation_method = "shap"
            except Exception:
                # If SHAP fails for any reason, keep permutation fallback.
                explanation_method = "permutation"

        return OnnxInferenceResult(
            model_id=str(model.id),
            model_version=model.version,
            model_type=str(_enum_value(model.model_type)),
            fraud_probability=float(fraud_prob),
            top_features=top_features,
            explanation_method=explanation_method,
            shap_feature_keys=shap_feature_keys,
            shap_values=shap_values,
            raw_output=outputs,
        )

