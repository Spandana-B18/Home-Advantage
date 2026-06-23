"""
OCR Service — thin wrapper around ContentUnderstandingClient.
Converts raw document bytes into a normalised text + structure payload.
"""

from __future__ import annotations

from clients.content_understanding_client import ContentUnderstandingClient
from utils.logger import get_logger

logger = get_logger(__name__)


class OCRService:
    def __init__(self, client: ContentUnderstandingClient) -> None:
        self._client = client

    def run(self, document_bytes: bytes, blob_name: str = "") -> dict:
        """
        Analyse document bytes and return the Content Understanding result dict.

        Result keys: raw_text, pages, tables, key_values
        """
        logger.info("Running OCR on document '%s' (%d bytes).", blob_name, len(document_bytes))
        result = self._client.analyze_document(document_bytes, blob_name=blob_name)
        logger.info(
            "OCR complete — extracted %d chars of text.",
            len(result.get("raw_text", "")),
        )
        return result
