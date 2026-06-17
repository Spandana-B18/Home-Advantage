"""
Centralised logging setup.
Call get_logger(__name__) in every module.
"""

import logging
import sys
from datetime import datetime, timezone

from config import settings


class BlobBlockHandler(logging.Handler):
    """
    Buffers log records in memory and flushes to a block blob in Azure
    Blob Storage. Flushes automatically every FLUSH_EVERY records and
    on process exit via atexit.
    """

    FLUSH_EVERY = 20  # flush after this many records

    def __init__(self, container: str) -> None:
        super().__init__()
        self._container = container
        self._buffer: list[str] = []
        self._client = None
        self._blob_name = (
            f"logs/{datetime.now(timezone.utc).strftime('%Y-%m-%d_%H-%M-%S')}.log"
        )
        self._init_client()

        import atexit
        atexit.register(self.flush_to_blob)

    def _init_client(self) -> None:
        if not settings.AZURE_STORAGE_CONNECTION_STRING:
            return
        try:
            from azure.storage.blob import BlobServiceClient

            service = BlobServiceClient.from_connection_string(
                settings.AZURE_STORAGE_CONNECTION_STRING
            )
            self._client = service.get_blob_client(self._container, self._blob_name)
        except Exception:
            self._client = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._buffer.append(self.format(record))
            if len(self._buffer) >= self.FLUSH_EVERY:
                self.flush_to_blob()
        except Exception:
            self.handleError(record)

    def flush_to_blob(self) -> None:
        if self._client is None or not self._buffer:
            return
        try:
            content = "\n".join(self._buffer) + "\n"
            # Download existing content (if blob already exists) then overwrite
            try:
                existing = self._client.download_blob().readall().decode("utf-8")
            except Exception:
                existing = ""
            self._client.upload_blob(
                (existing + content).encode("utf-8"), overwrite=True
            )
            self._buffer.clear()
        except Exception:
            pass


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

        blob_handler = BlobBlockHandler(settings.AZURE_BLOB_LOG_CONTAINER)
        blob_handler.setFormatter(formatter)
        logger.addHandler(blob_handler)

    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logger.setLevel(level)
    return logger
