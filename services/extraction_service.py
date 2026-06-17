"""
Extraction Service — sends OCR text to Azure OpenAI and returns structured JSON.

Field definitions and business rules are loaded dynamically from fields_config.json at runtime.
"""

from __future__ import annotations

from clients.openai_client import OpenAIClient
from config.settings import load_business_rules, load_fields_config
from utils.logger import get_logger

logger = get_logger(__name__)


class ExtractionService:
    def __init__(self, client: OpenAIClient) -> None:
        self._client = client

    def run(self, ocr_result: dict) -> dict:
        """
        Extract configured fields from OCR output and return a structured dict.

        Args:
            ocr_result: Output from OCRService.run() — must contain 'raw_text'.

        Returns:
            dict mapping each configured field name → extracted value.
        """
        fields = load_fields_config()
        business_rules = load_business_rules()

        if not fields:
            logger.warning(
                "No extraction fields configured. "
                "Returning empty output. "
                "Populate fields_config.json before running."
            )
            return {}

        raw_text = ocr_result.get("raw_text", "")
        logger.info(
            "Extracting %d fields from %d chars of OCR text with %d business rules.",
            len(fields),
            len(raw_text),
            len(business_rules),
        )

        extracted = self._client.extract_fields(
            raw_text,
            fields,
            business_rules,
            key_values=ocr_result.get("key_values", {}),
        )

        logger.info("Extraction complete — %d fields returned.", len(extracted))
        return extracted