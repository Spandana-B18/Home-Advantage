"""
Azure Blob Storage client wrapper.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from azure.storage.blob import BlobPrefix, BlobSasPermissions, BlobServiceClient, generate_blob_sas

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)


class BlobStorageClient:
    def __init__(self) -> None:
        self._service = BlobServiceClient.from_connection_string(
            settings.AZURE_STORAGE_CONNECTION_STRING
        )
        logger.info("BlobStorageClient initialised.")

    def download_blob(self, container: str, blob_name: str) -> bytes:
        container_client = self._service.get_container_client(container)
        return container_client.download_blob(blob_name).readall()

    def list_containers(self) -> list[str]:
        """Return all container names, excluding system containers (e.g. $logs)."""
        return [
            c["name"]
            for c in self._service.list_containers()
            if not c["name"].startswith("$")
        ]

    def list_blobs(self, container: str) -> list[str]:
        container_client = self._service.get_container_client(container)
        return [b.name for b in container_client.list_blobs()]

    def list_blobs_hierarchical(self, container: str, prefix: str = "") -> dict:
        """Return folders and files at the given prefix level (one level deep)."""
        container_client = self._service.get_container_client(container)
        folders = []
        files = []
        for item in container_client.walk_blobs(name_starts_with=prefix, delimiter="/"):
            if isinstance(item, BlobPrefix):
                folders.append(item.name)   # e.g. "FolderName/"
            else:
                files.append(item.name)     # e.g. "FolderName/file.pdf" or "file.pdf"
        return {"folders": folders, "files": files}

    def generate_sas_url(self, container: str, blob_name: str, hours: int = 1) -> str:
        """Return a time-limited SAS URL for read access to a blob."""
        account_name = self._service.account_name
        account_key = self._service.credential.account_key
        sas_token = generate_blob_sas(
            account_name=account_name,
            container_name=container,
            blob_name=blob_name,
            account_key=account_key,
            permission=BlobSasPermissions(read=True),
            expiry=datetime.now(timezone.utc) + timedelta(hours=hours),
        )
        return f"https://{account_name}.blob.core.windows.net/{container}/{blob_name}?{sas_token}"

    def upload_blob(
        self,
        container: str,
        blob_name: str,
        data: bytes | str,
        overwrite: bool = True,
    ) -> None:
        if isinstance(data, str):
            data = data.encode("utf-8")
        container_client = self._service.get_container_client(container)
        container_client.upload_blob(blob_name, data, overwrite=overwrite)
        logger.info("Uploaded %d bytes to '%s/%s'.", len(data), container, blob_name)
