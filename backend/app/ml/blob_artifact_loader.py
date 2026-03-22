from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Callable, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    from azure.storage.blob import BlobServiceClient  # type: ignore
except Exception:  # pragma: no cover
    BlobServiceClient = None


def _parse_blob_path(artifact_path: str, default_container: str) -> Tuple[str, str]:
    """
    Interpret MLModel.artifact_path into (container, blob_name).

    Supported formats:
    - "container/blob_name.onnx"
    - "ml-models/fraud-classifier-2.0.0.onnx" (common in this repo)
    - "/abs/path" => will be treated as filename-like (caller should check local first)
    """
    p = str(artifact_path or "").lstrip("/")
    if not p:
        return default_container, ""

    # If it's already a container/blob style.
    if "/" in p:
        container, blob_name = p.split("/", 1)
        return container, blob_name

    return default_container, p


def _default_cache_dir() -> Path:
    return Path(os.getenv("ML_ONNX_CACHE_DIR", "")).expanduser() if os.getenv("ML_ONNX_CACHE_DIR") else (Path(__file__).resolve().parent / "models_cache")


async def ensure_blob_cached(
    *,
    artifact_path: str,
    connection_string: str,
    cache_dir: Optional[Path] = None,
    default_container: str = "ml-models",
    blob_downloader: Optional[Callable[[str, str, str, Path], None]] = None,
) -> Path | None:
    """
    Download blob artifact into local cache and return the local file path.
    Returns None if download cannot happen.
    """
    if not artifact_path:
        return None

    cache_dir = cache_dir or _default_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)

    container, blob_name = _parse_blob_path(artifact_path, default_container=default_container)
    if not blob_name:
        return None

    # Keep container separation in cache to avoid collisions.
    local_path = cache_dir / container / blob_name
    local_path.parent.mkdir(parents=True, exist_ok=True)

    if local_path.exists() and local_path.stat().st_size > 0:
        return local_path

    if BlobServiceClient is None and blob_downloader is None:  # pragma: no cover
        logger.info("Azure Blob loader unavailable (azure-storage-blob missing).")
        return None

    def _download() -> None:
        if blob_downloader is not None:
            blob_downloader(connection_string, container, blob_name, local_path)
            return
        if BlobServiceClient is None:
            raise RuntimeError("azure-storage-blob not installed")
        svc = BlobServiceClient.from_connection_string(connection_string)
        blob_client = svc.get_blob_client(container=container, blob=blob_name)
        download_stream = blob_client.download_blob()
        data = download_stream.readall()
        with open(local_path, "wb") as f:
            f.write(data)

    try:
        await asyncio.to_thread(_download)
        return local_path if local_path.exists() and local_path.stat().st_size > 0 else None
    except Exception:
        logger.exception("Failed to download blob artifact: %s/%s", container, blob_name)
        return None

