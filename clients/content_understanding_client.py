"""
Azure AI Content Understanding client.
Uses the Content Understanding REST API via Azure AI Foundry.
"""

from __future__ import annotations

import time

import requests

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_API_VERSION = "2024-12-01-preview"
_POLL_INTERVAL_SECONDS = 5
_DEFAULT_TIMEOUT_SECONDS = 600


class ContentUnderstandingClient:
    def __init__(self) -> None:
        self._endpoint = settings.AZURE_CONTENT_UNDERSTANDING_ENDPOINT.rstrip("/")
        self._headers = {"Ocp-Apim-Subscription-Key": settings.AZURE_CONTENT_UNDERSTANDING_KEY}
        logger.info("ContentUnderstandingClient initialised (endpoint: %s).", self._endpoint)

    def submit_document(self, document_bytes: bytes, blob_name: str = "") -> str:
        """Submit document for analysis and return the operation URL to poll."""
        logger.info(
            "Submitting '%s' (%d bytes) to Content Understanding.", blob_name, len(document_bytes)
        )
        analyzer_id = settings.AZURE_CONTENT_UNDERSTANDING_MODEL
        submit_url = (
            f"{self._endpoint}/contentunderstanding/analyzers/{analyzer_id}:analyze"
        )
        resp = requests.post(
            submit_url,
            params={"api-version": _API_VERSION},
            headers={**self._headers, "Content-Type": "application/octet-stream"},
            data=document_bytes,
            timeout=60,
        )
        resp.raise_for_status()

        operation_url = resp.headers.get("Operation-Location")
        if not operation_url:
            raise RuntimeError(
                "No Operation-Location header in Content Understanding response."
            )
        logger.info("Operation submitted: %s", operation_url)
        return operation_url

    def poll_result(
        self,
        operation_url: str,
        timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS,
        progress_callback=None,
    ) -> dict:
        """
        Poll the operation URL until succeeded, failed, or timeout.

        Args:
            operation_url:     URL returned by submit_document.
            timeout_seconds:   Max seconds to wait. Defaults to 600s (10 min).
            progress_callback: Optional callable(elapsed_seconds, status_str).
                               Called on every poll cycle for UI progress reporting.
        """
        start = time.time()

        while True:
            elapsed = int(time.time() - start)

            if elapsed > timeout_seconds:
                raise TimeoutError(
                    f"Content Understanding did not complete within {timeout_seconds}s "
                    f"({timeout_seconds // 60}m). "
                    "The document may be too large or the service is under load — "
                    "please try again."
                )

            poll = requests.get(operation_url, headers=self._headers, timeout=30)
            poll.raise_for_status()
            body = poll.json()

            # Normalise to lowercase — Azure returns "Succeeded"/"Failed"/"Running" etc.
            status = body.get("status", "").lower()

            logger.debug("Poll at %ds — status: %s", elapsed, status)

            if progress_callback:
                try:
                    progress_callback(elapsed, status)
                except Exception:
                    pass  # Never let a UI callback crash the poll loop

            if status == "succeeded":
                logger.info("Analysis succeeded after %ds.", elapsed)
                return _parse_result(body.get("result", {}))

            if status in ("failed", "canceled"):
                error_detail = body.get("error", {})
                raise RuntimeError(
                    f"Content Understanding analysis {status}: {error_detail}"
                )

            time.sleep(_POLL_INTERVAL_SECONDS)

    def analyze_document(self, document_bytes: bytes, blob_name: str = "") -> dict:
        """Convenience method: submit + poll (no progress callback)."""
        operation_url = self.submit_document(document_bytes, blob_name)
        return self.poll_result(operation_url)


def _parse_result(result: dict) -> dict:
    raw_text = ""
    pages = []
    tables = []
    key_values = {}

    for content in result.get("contents", []):
        raw_text += content.get("markdown", "") + "\n"

        for i, page in enumerate(content.get("pages", []), 1):
            words = [w.get("content", "") for w in page.get("words", [])]
            pages.append({"page_number": i, "text_blocks": words})

        for table in content.get("tables", []):
            rows: dict[int, dict[int, str]] = {}
            for cell in table.get("cells", []):
                r, c = cell.get("rowIndex", 0), cell.get("columnIndex", 0)
                rows.setdefault(r, {})[c] = cell.get("content", "")
            table_rows = [
                [rows[r][c] for c in sorted(rows[r])] for r in sorted(rows)
            ]
            tables.append(table_rows)

        for key, val in content.get("fields", {}).items():
            if isinstance(val, dict):
                key_values[key] = val.get("valueString") or val.get("content", "")
            else:
                key_values[key] = str(val)

    return {
        "raw_text": raw_text.strip(),
        "pages": pages,
        "tables": tables,
        "key_values": key_values,
    }