"""Azure Blob Storage integration for ML model artifacts and report files."""
from __future__ import annotations
import os
from typing import Optional
import structlog

logger = structlog.get_logger(__name__)


async def upload_blob(container: str, blob_name: str, data: bytes, content_type: str = "application/octet-stream") -> Optional[str]:
    """Upload bytes to Azure Blob Storage. Returns the blob URL or None."""
    conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
    if not conn_str:
        logger.warning("azure_storage_not_configured")
        return None
    try:
        from azure.storage.blob.aio import BlobServiceClient
        async with BlobServiceClient.from_connection_string(conn_str) as client:
            container_client = client.get_container_client(container)
            try:
                await container_client.create_container()
            except Exception:
                pass
            blob_client = container_client.get_blob_client(blob_name)
            await blob_client.upload_blob(data, overwrite=True, content_settings={"content_type": content_type})
            return blob_client.url
    except Exception as exc:
        logger.error("azure_storage_upload_failed", blob=blob_name, error=str(exc))
        return None


async def download_blob(container: str, blob_name: str) -> Optional[bytes]:
    """Download blob bytes from Azure Blob Storage."""
    conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
    if not conn_str:
        return None
    try:
        from azure.storage.blob.aio import BlobServiceClient
        async with BlobServiceClient.from_connection_string(conn_str) as client:
            blob_client = client.get_blob_client(container=container, blob=blob_name)
            stream = await blob_client.download_blob()
            return await stream.readall()
    except Exception as exc:
        logger.warning("azure_storage_download_failed", blob=blob_name, error=str(exc))
        return None
