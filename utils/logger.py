"""
Centralised logging setup.
Call get_logger(__name__) in every module.
Call rotate_log(doc_name) at the start of each document processing.
"""

import logging
import sys
from datetime import datetime, timezone

from config import settings

_blob_handler: "BlobAppendHandler | None" = None


class BlobAppendHandler(logging.Handler):
    """Writes each log record immediately to an append blob in Azure Blob Storage."""

    def __init__(self, container: str) -> None:
        super().__init__()
        self._container = container
        self._service = None
        self._client = None
        self._connect()

    def _connect(self) -> None:
        if not settings.AZURE_STORAGE_CONNECTION_STRING:
            return
        try:
            from azure.storage.blob import BlobServiceClient
            self._service = BlobServiceClient.from_connection_string(
                settings.AZURE_STORAGE_CONNECTION_STRING
            )
        except Exception:
            self._service = None

    def _new_blob(self, label: str = "") -> None:
        if self._service is None:
            return
        try:
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
            safe = "".join(
                c if c.isalnum() or c in "-_" else "_"
                for c in label.rsplit(".", 1)[0][:50]
            ) if label else ""
            blob_name = f"logs/{safe}_{timestamp}.log" if safe else f"logs/{timestamp}.log"
            client = self._service.get_blob_client(self._container, blob_name)
            client.create_append_blob()
            self._client = client
        except Exception:
            self._client = None

    def rotate(self, label: str = "") -> None:
        """Start a new log blob — call at the start of each document processing."""
        self._new_blob(label)

    def emit(self, record: logging.LogRecord) -> None:
        if self._client is None:
            return
        try:
            self._client.append_block((self.format(record) + "\n").encode("utf-8"))
        except Exception:
            self.handleError(record)


def _get_blob_handler() -> "BlobAppendHandler | None":
    global _blob_handler
    if _blob_handler is None:
        _blob_handler = BlobAppendHandler(settings.AZURE_BLOB_LOG_CONTAINER)
    return _blob_handler


def rotate_log(doc_name: str = "") -> None:
    """Create a fresh log blob for a new document processing run."""
    handler = _get_blob_handler()
    if handler is not None:
        handler.rotate(doc_name)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)

    if not logger.handlers:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

        blob_handler = _get_blob_handler()
        if blob_handler is not None:
            blob_handler.setFormatter(formatter)
            logger.addHandler(blob_handler)

    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logger.setLevel(level)
    return logger
