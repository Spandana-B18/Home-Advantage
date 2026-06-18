"""
Persists pipeline outputs (structured JSON + run logs) back to Azure Blob Storage.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from clients.blob_storage_client import BlobStorageClient
from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)


class OutputStore:
    def __init__(self, blob_client: BlobStorageClient) -> None:
        self._blob = blob_client
        self._container = settings.AZURE_BLOB_OUTPUT_CONTAINER

    def save_result(self, blob_name: str, extracted_data: dict, run_metadata: dict) -> str:
        """
        Serialise the extraction result + metadata and upload to the output container.

        Returns the blob path of the saved output.
        """
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        stem = blob_name.rsplit(".", 1)[0]
        output_blob_name = f"{stem}_extracted_{timestamp}.json"

        payload = {
            "source_document": blob_name,
            "processed_at": timestamp,
            "run_metadata": run_metadata,
            "extracted_fields": extracted_data,
        }

        self._blob.upload_blob(
            container=self._container,
            blob_name=output_blob_name,
            data=json.dumps(payload, indent=2, ensure_ascii=False),
        )

        logger.info("Saved extraction result to '%s/%s'.", self._container, output_blob_name)
        return f"{self._container}/{output_blob_name}"

    def save_log(self, blob_name: str, log_lines: list[str]) -> str:
        """Upload a plain-text run log alongside the extracted JSON."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        stem = blob_name.rsplit(".", 1)[0]
        log_blob_name = f"{stem}_run_{timestamp}.log"

        self._blob.upload_blob(
            container=self._container,
            blob_name=log_blob_name,
            data="\n".join(log_lines),
        )

        logger.info("Saved run log to '%s/%s'.", self._container, log_blob_name)
        return f"{self._container}/{log_blob_name}"
