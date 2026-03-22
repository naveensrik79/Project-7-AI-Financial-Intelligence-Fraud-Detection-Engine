from __future__ import annotations

import asyncio
import types
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest

from app.ml.blob_artifact_loader import ensure_blob_cached
from app.ml.feature_engineering import FeatureEngineeringResult
from app.ml.onnx_inference import InferenceTopFeature, OnnxFraudInferenceService


def test_ensure_blob_cached_downloads_and_caches(tmp_path: Path) -> None:
    calls: list[tuple[str, str, str]] = []

    def _downloader(
        _connection_string: str,
        container: str,
        blob_name: str,
        local_path: Path,
    ) -> None:
        calls.append((_connection_string, container, blob_name))
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(b"onnx-contents")

    res_path = asyncio.run(
        ensure_blob_cached(
            artifact_path="ml-models/test-model.onnx",
            connection_string="dummy",
            cache_dir=tmp_path,
            default_container="ml-models",
            blob_downloader=_downloader,
        )
    )

    assert res_path is not None
    assert res_path.exists()
    assert res_path.read_bytes() == b"onnx-contents"
    assert len(calls) == 1


def test_ensure_blob_cached_avoids_redownload(tmp_path: Path) -> None:
    local_path = tmp_path / "ml-models" / "test-model.onnx"
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(b"already-there")

    calls = 0

    def _downloader(
        _connection_string: str,
        _container: str,
        _blob_name: str,
        _local_path: Path,
    ) -> None:
        nonlocal calls
        calls += 1

    res_path = asyncio.run(
        ensure_blob_cached(
            artifact_path="ml-models/test-model.onnx",
            connection_string="dummy",
            cache_dir=tmp_path,
            default_container="ml-models",
            blob_downloader=_downloader,
        )
    )

    assert res_path is not None
    assert res_path.exists()
    assert calls == 0


def test_onnx_try_infer_schema_mismatch_returns_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Stub artifact resolution.
    model_artifact = tmp_path / "model.onnx"
    model_artifact.write_bytes(b"fake")
    monkeypatch.setattr(
        "app.ml.onnx_inference._resolve_artifact_path",
        lambda _artifact_path: model_artifact,
    )

    class DummyInput:
        name = "input"

        # Expect 2 features, but we'll provide 3.
        shape = [None, 2]

    class DummySession:
        def __init__(self, _path: str, providers: list[str]) -> None:
            self._input = DummyInput()

        def get_inputs(self) -> list[DummyInput]:
            return [self._input]

        def run(self, _outputs: Any, _feed: Dict[str, Any]) -> list[np.ndarray]:
            return [np.array([0.7], dtype=np.float32)]

    class DummyOnnxRuntime:
        InferenceSession = DummySession

    import app.ml.onnx_inference as onnx_inference_module

    monkeypatch.setattr(onnx_inference_module, "onnxruntime", DummyOnnxRuntime)

    onnx_inference_module.OnnxFraudInferenceService._session_cache.clear()

    input_features = ["a", "b", "c"]
    features_res = FeatureEngineeringResult(
        features={"a": 1.0, "b": 2.0, "c": 3.0},
        feature_order=input_features,
    )

    model = types.SimpleNamespace(
        id=uuid.uuid4(),
        version="1",
        model_type=types.SimpleNamespace(value="fraud_classifier"),
        artifact_path="ignored",
        parameters={"input_features": input_features},
    )

    tx = types.SimpleNamespace(id=uuid.uuid4(), processed_at=None)
    entity = types.SimpleNamespace(id=uuid.uuid4())
    session = types.SimpleNamespace()

    res = asyncio.run(
        OnnxFraudInferenceService.try_infer(
            session=session,
            tx=tx,
            entity=entity,
            model=model,
            features_res=features_res,
            compute_top_features=False,
        )
    )

    assert res is None


def test_onnx_try_infer_shap_import_failure_falls_back_to_permutation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Stub artifact resolution.
    model_artifact = tmp_path / "model.onnx"
    model_artifact.write_bytes(b"fake")
    monkeypatch.setattr(
        "app.ml.onnx_inference._resolve_artifact_path",
        lambda _artifact_path: model_artifact,
    )

    class DummyInput:
        name = "input"
        shape = [None, 10]

    class DummySession:
        def __init__(self, _path: str, providers: list[str]) -> None:
            self._input = DummyInput()

        def get_inputs(self) -> list[DummyInput]:
            return [self._input]

        def run(self, _outputs: Any, _feed: Dict[str, Any]) -> list[np.ndarray]:
            return [np.array([0.8], dtype=np.float32)]

    class DummyOnnxRuntime:
        InferenceSession = DummySession

    import app.ml.onnx_inference as onnx_inference_module

    monkeypatch.setattr(onnx_inference_module, "onnxruntime", DummyOnnxRuntime)
    onnx_inference_module.OnnxFraudInferenceService._session_cache.clear()

    # Force SHAP import to fail early.
    import builtins
    real_import = builtins.__import__

    def _import_hook(name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0):  # type: ignore[no-untyped-def]
        if name == "shap":
            raise ImportError("forced for test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _import_hook)

    input_features = [f"f{i}" for i in range(10)]
    features_res = FeatureEngineeringResult(
        features={k: float(i + 1) for i, k in enumerate(input_features)},
        feature_order=input_features,
    )

    model = types.SimpleNamespace(
        id=uuid.uuid4(),
        version="1",
        model_type=types.SimpleNamespace(value="fraud_classifier"),
        artifact_path="ignored",
        parameters={"input_features": input_features},
    )

    tx = types.SimpleNamespace(id=uuid.uuid4(), processed_at=None)
    entity = types.SimpleNamespace(id=uuid.uuid4())
    session = types.SimpleNamespace()

    res = asyncio.run(
        OnnxFraudInferenceService.try_infer(
            session=session,
            tx=tx,
            entity=entity,
            model=model,
            features_res=features_res,
            compute_top_features=True,
            top_k=5,
        )
    )

    assert res is not None
    assert res.explanation_method == "permutation"
    assert isinstance(res.top_features, list)
    assert len(res.top_features) == 5

