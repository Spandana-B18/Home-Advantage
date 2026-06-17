"""
Document Processor — orchestrates the full end-to-end pipeline:

  1. Retrieve PDF bytes from Azure Blob Storage
  2. Run OCR via Azure Content Understanding
  3. Extract fields via Azure OpenAI
  4. Persist results back to Azure Blob Storage
  5. Return structured output to the caller (Streamlit UI)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from clients.blob_storage_client import BlobStorageClient
from clients.content_understanding_client import ContentUnderstandingClient
from clients.openai_client import OpenAIClient
from config import settings
from services.extraction_service import ExtractionService
from services.ocr_service import OCRService
from utils.logger import get_logger
from utils.output_store import OutputStore

logger = get_logger(__name__)


@dataclass
class ProcessingResult:
    blob_name: str
    extracted_fields: dict
    ocr_raw_text: str
    output_blob_path: str
    log_blob_path: str
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.errors


class DocumentProcessor:
    def __init__(self) -> None:
        self._blob_client = BlobStorageClient()
        self._ocr_service = OCRService(ContentUnderstandingClient())
        self._extraction_service = ExtractionService(OpenAIClient())
        self._output_store = OutputStore(self._blob_client)

    def process_from_bytes(self, blob_name: str, pdf_bytes: bytes) -> ProcessingResult:
        """Run the pipeline using already-loaded bytes (skips blob download)."""
        run_log: list[str] = []
        errors: list[str] = []

        def log(msg: str) -> None:
            logger.info(msg)
            run_log.append(f"{datetime.now(timezone.utc).isoformat()} {msg}")

        log(f"Pipeline start — document: {blob_name} (local upload, {len(pdf_bytes)} bytes)")

        # Step 2: OCR
        log("Step 2/4 — Running OCR via Azure Content Understanding.")
        try:
            ocr_result = self._ocr_service.run(pdf_bytes, blob_name=blob_name)
            log(f"  OCR produced {len(ocr_result.get('raw_text', ''))} chars.")
        except Exception as exc:
            errors.append(f"OCR failed: {exc}")
            logger.error("OCR error: %s", exc)
            ocr_result = {"raw_text": "", "pages": [], "tables": [], "key_values": {}}

        # Step 3: Field Extraction
        log("Step 3/4 — Extracting fields via Azure OpenAI.")
        try:
            extracted_fields = self._extraction_service.run(ocr_result)
            log(f"  Extracted {len(extracted_fields)} fields.")
        except Exception as exc:
            errors.append(f"Field extraction failed: {exc}")
            logger.error("Extraction error: %s", exc)
            extracted_fields = {}

        # Step 4: Persist
        log("Step 4/4 — Saving results to Blob Storage.")
        run_metadata = {
            "ocr_model": settings.AZURE_CONTENT_UNDERSTANDING_MODEL,
            "openai_deployment": settings.AZURE_OPENAI_DEPLOYMENT,
            "errors": errors,
        }
        try:
            output_blob_path = self._output_store.save_result(blob_name, extracted_fields, run_metadata)
            log_blob_path = self._output_store.save_log(blob_name, run_log)
            log(f"  Outputs saved: {output_blob_path}")
        except Exception as exc:
            errors.append(f"Output storage failed: {exc}")
            logger.error("Output storage error: %s", exc)
            output_blob_path = ""
            log_blob_path = ""

        log("Pipeline complete.")
        return ProcessingResult(
            blob_name=blob_name,
            extracted_fields=extracted_fields,
            ocr_raw_text=ocr_result.get("raw_text", ""),
            output_blob_path=output_blob_path,
            log_blob_path=log_blob_path,
            errors=errors,
        )

    def process(self, blob_name: str) -> ProcessingResult:
        """
        Run the full pipeline for a single document.

        Args:
            blob_name: Name of the blob in the input container.

        Returns:
            ProcessingResult with extracted fields and storage paths.
        """
        run_log: list[str] = []
        errors: list[str] = []

        def log(msg: str) -> None:
            logger.info(msg)
            run_log.append(f"{datetime.now(timezone.utc).isoformat()} {msg}")

        log(f"Pipeline start — document: {blob_name}")

        # ── Step 1: Retrieve document from Blob Storage ───────────────────────
        log("Step 1/4 — Retrieving document from Blob Storage.")
        try:
            document_bytes = self._blob_client.download_blob(
                container=settings.AZURE_BLOB_INPUT_CONTAINER,
                blob_name=blob_name,
            )
            log(f"  Retrieved {len(document_bytes)} bytes.")
        except Exception as exc:
            errors.append(f"Blob download failed: {exc}")
            logger.error("Blob download error: %s", exc)
            return ProcessingResult(
                blob_name=blob_name,
                extracted_fields={},
                ocr_raw_text="",
                output_blob_path="",
                log_blob_path="",
                errors=errors,
            )

        # ── Step 2: OCR + Layout Analysis ─────────────────────────────────────
        log("Step 2/4 — Running OCR via Azure Content Understanding.")
        try:
            ocr_result = self._ocr_service.run(document_bytes, blob_name=blob_name)
            log(f"  OCR produced {len(ocr_result.get('raw_text', ''))} chars.")
        except Exception as exc:
            errors.append(f"OCR failed: {exc}")
            logger.error("OCR error: %s", exc)
            ocr_result = {"raw_text": "", "pages": [], "tables": [], "key_values": {}}

        # ── Step 3: Field Extraction via Azure OpenAI ─────────────────────────
        log("Step 3/4 — Extracting fields via Azure OpenAI.")
        try:
            extracted_fields = self._extraction_service.run(ocr_result)
            log(f"  Extracted {len(extracted_fields)} fields.")
        except Exception as exc:
            errors.append(f"Field extraction failed: {exc}")
            logger.error("Extraction error: %s", exc)
            extracted_fields = {}

        # ── Step 4: Persist outputs to Blob Storage ───────────────────────────
        log("Step 4/4 — Saving results to Blob Storage.")
        run_metadata = {
            "ocr_model": settings.AZURE_CONTENT_UNDERSTANDING_MODEL,
            "openai_deployment": settings.AZURE_OPENAI_DEPLOYMENT,
            "errors": errors,
        }

        try:
            output_blob_path = self._output_store.save_result(
                blob_name, extracted_fields, run_metadata
            )
            log_blob_path = self._output_store.save_log(blob_name, run_log)
            log(f"  Outputs saved: {output_blob_path}")
        except Exception as exc:
            errors.append(f"Output storage failed: {exc}")
            logger.error("Output storage error: %s", exc)
            output_blob_path = ""
            log_blob_path = ""

        log("Pipeline complete.")

        return ProcessingResult(
            blob_name=blob_name,
            extracted_fields=extracted_fields,
            ocr_raw_text=ocr_result.get("raw_text", ""),
            output_blob_path=output_blob_path,
            log_blob_path=log_blob_path,
            errors=errors,
        )
