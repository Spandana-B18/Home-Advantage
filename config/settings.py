"""
Central configuration loader.
Reads environment variables (from .env) and fields_config.json.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT_DIR = Path(__file__).resolve().parent.parent
FIELDS_CONFIG_PATH = ROOT_DIR / "fields_config.json"

# ── Azure Blob Storage ────────────────────────────────────────────────────────
AZURE_STORAGE_CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
AZURE_BLOB_INPUT_CONTAINER = os.getenv("AZURE_BLOB_INPUT_CONTAINER", "transaction-documents")
AZURE_BLOB_OUTPUT_CONTAINER = os.getenv("AZURE_BLOB_OUTPUT_CONTAINER", "processed-outputs")

# ── Azure Content Understanding ───────────────────────────────────────────────
AZURE_CONTENT_UNDERSTANDING_ENDPOINT = os.getenv("AZURE_CONTENT_UNDERSTANDING_ENDPOINT", "")
AZURE_CONTENT_UNDERSTANDING_KEY = os.getenv("AZURE_CONTENT_UNDERSTANDING_KEY", "")
AZURE_CONTENT_UNDERSTANDING_MODEL = os.getenv("AZURE_CONTENT_UNDERSTANDING_MODEL", "prebuilt-layout")
AZURE_CONTENT_UNDERSTANDING_API_VERSION = os.getenv("AZURE_CONTENT_UNDERSTANDING_API_VERSION", "2025-11-01")

# ── Azure OpenAI ──────────────────────────────────────────────────────────────
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_KEY = os.getenv("AZURE_OPENAI_KEY", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION", "2024-12-01-preview")

# ── Azure SQL (Workstream 2 — Property Search) ────────────────────────────────
AZURE_SQL_SERVER = os.getenv("DB_SERVER", "")
AZURE_SQL_DATABASE = os.getenv("DB_DATABASE", "")
AZURE_SQL_USER = os.getenv("DB_USER", "")
AZURE_SQL_PASSWORD = os.getenv("DB_PASSWORD", "")
# Driver name as it appears in the ODBC connection string (curly braces included).
# Run `odbcinst -q -d` (Linux/Mac) or check ODBC Data Sources (Windows) to list installed drivers.
AZURE_SQL_DRIVER = os.getenv("DB_DRIVER", "{ODBC Driver 18 for SQL Server}")

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
AZURE_BLOB_LOG_CONTAINER = os.getenv("AZURE_BLOB_LOG_CONTAINER", "$logs")


def load_fields_config() -> list[dict]:
    """Load extraction field definitions from fields_config.json."""
    if not FIELDS_CONFIG_PATH.exists():
        return []
    with open(FIELDS_CONFIG_PATH, "r", encoding="utf-8") as f:
        content = f.read().strip()
    if not content:
        return []
    data = json.loads(content)
    return data.get("extraction_fields", [])


def load_business_rules() -> list[str]:
    """Load business rules from fields_config.json."""
    if not FIELDS_CONFIG_PATH.exists():
        return []
    with open(FIELDS_CONFIG_PATH, "r", encoding="utf-8") as f:
        content = f.read().strip()
    if not content:
        return []
    data = json.loads(content)
    return data.get("business_rules", [])