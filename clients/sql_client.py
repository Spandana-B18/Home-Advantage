"""
Azure SQL read-only client for MLS property search (Workstream 2).

ALL queries are built with parameterized placeholders (?). User input is
NEVER interpolated directly into SQL strings — only passed as bound params.

Adding a new filter: add one row to _FILTER_DEFS. No other code changes needed.
"""

from __future__ import annotations

from typing import Any, Callable, NamedTuple

import pyodbc

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)


class _Filter(NamedTuple):
    """Declares how one filter key maps to a SQL condition."""
    key: str           # key in the filters dict produced by OpenAI
    sql: str           # parameterised SQL condition — use ? as the placeholder
    transform: Callable  # converts the raw filter value → the bound SQL parameter


# ── Filter definitions ────────────────────────────────────────────────────────
# Each row is: (filter key, SQL condition, value transform).
# To add a new filter, add a row here — nothing else needs to change.
#
# transform examples:
#   int          — cast to integer  (bigint columns)
#   float        — cast to float    (numeric nvarchar columns via TRY_CAST)
#   str          — pass as-is       (exact-match text columns)
#   lambda v: f"%{v}%" — wrap with wildcards (LIKE / partial-match columns)
#
_FILTER_DEFS: list[_Filter] = [
    # ── bigint columns ────────────────────────────────────────────────────────
    _Filter("beds_min",           "Beds >= ?",               int),
    _Filter("price_min",          "ListPrice >= ?",          int),
    _Filter("price_max",          "ListPrice <= ?",          int),
    _Filter("year_built_min",     "YearBuilt >= ?",          int),
    _Filter("year_built_max",     "YearBuilt <= ?",          int),
    _Filter("days_on_market_max", "DaysOnMarket <= ?",       int),
    _Filter("sqft_min",           "Size >= ?",               int),

    # ── nvarchar columns that hold numeric text → cast at query time ──────────
    _Filter("baths_min",    "TRY_CAST(Baths AS FLOAT) >= ?",   float),
    _Filter("lot_size_min", "TRY_CAST(LotSize AS FLOAT) >= ?", float),

    # ── exact-match text columns ──────────────────────────────────────────────
    _Filter("status", "Status = ?", str),

    # ── partial-match text columns (LIKE with % wildcards) ───────────────────
    # PropertyType: 500+ variants across MLS feeds → substring match handles all.
    # City: no dedicated column, city name is embedded in Address string.
    _Filter("property_type",  "PropertyType LIKE ?",  lambda v: f"%{v}%"),
    _Filter("city",           "Address LIKE ?",        lambda v: f"%{v}%"),
    _Filter("listing_agent",  "ListingAgent LIKE ?",   lambda v: f"%{v}%"),
    _Filter("listing_office", "ListingOffice LIKE ?",  lambda v: f"%{v}%"),

    # ── TODO: add more filters here as needed, e.g.: ─────────────────────────
    # _Filter("new_construction", "NewConstruction = ?", lambda v: 1 if v else 0),
    # _Filter("subdivision",      "Subdivision LIKE ?",  lambda v: f"%{v}%"),
]

# ── Columns to SELECT ─────────────────────────────────────────────────────────
# Location (geography) excluded — pyodbc returns it as raw bytes.
# Images / OpenHouses excluded — large blobs not useful for search display.
_SELECT_COLUMNS = [
    "Beds", "ListPrice", "Size", "YearBuilt", "DaysOnMarket", "DaysOnHJI",
    "Baths", "LotSize", "Floors",
    "Status", "PropertyType", "ListingType",
    "Address", "Area", "County", "Subdivision", "Style",
    "ListingAgent", "ListingOffice", "Description",
    "ListingDate", "LastUpdated",
    "NewConstruction",
    "Latitude", "Longitude",
]

_COLUMNS_SQL = ", ".join(f"[{col}]" for col in _SELECT_COLUMNS)


class SQLClient:
    """Read-only client for querying the MLSListingsTemp table."""

    def __init__(self) -> None:
        self._conn_str = (
            f"DRIVER={settings.AZURE_SQL_DRIVER};"
            f"SERVER={settings.AZURE_SQL_SERVER};"
            f"DATABASE={settings.AZURE_SQL_DATABASE};"
            f"UID={settings.AZURE_SQL_USER};"
            f"PWD={settings.AZURE_SQL_PASSWORD};"
            "Encrypt=yes;"
            "TrustServerCertificate=no;"
            "Connection Timeout=30;"
        )
        logger.info(
            "SQLClient configured — server: %s, database: %s",
            settings.AZURE_SQL_SERVER,
            settings.AZURE_SQL_DATABASE,
        )

    def search_listings(self, filters: dict) -> list[dict[str, Any]]:
        """
        Build and execute a parameterised SELECT against MLSListingsTemp.

        Iterates _FILTER_DEFS to build WHERE conditions dynamically.
        Results are capped at TOP 50.
        """
        conditions: list[str] = []
        params: list[Any] = []

        # Build WHERE clause by looping over the filter definitions table.
        for f in _FILTER_DEFS:
            value = filters.get(f.key)
            if value is None:
                continue
            conditions.append(f.sql)
            params.append(f.transform(value))

        # semantic_query is intentionally not in _FILTER_DEFS — it doesn't
        # map to a SQL condition yet (reserved for Azure AI Search integration).
        if filters.get("semantic_query"):
            logger.info(
                "semantic_query captured but not yet applied: %s",
                filters["semantic_query"],
            )

        where_clause = " AND ".join(conditions) if conditions else "1=1"
        query = f"SELECT TOP 50 {_COLUMNS_SQL} FROM MLSListingsTemp WHERE {where_clause}"

        logger.info("Executing SQL | %d condition(s) | %s", len(conditions), query)
        logger.debug("Bound params: %s", params)

        with pyodbc.connect(self._conn_str) as conn:
            conn.setdecoding(pyodbc.SQL_CHAR, encoding="utf-8")
            conn.setdecoding(pyodbc.SQL_WCHAR, encoding="utf-8")
            cursor = conn.cursor()
            cursor.execute(query, params)
            columns = [col[0] for col in cursor.description]
            rows = cursor.fetchall()

        results = [dict(zip(columns, row)) for row in rows]
        logger.info("search_listings returned %d row(s).", len(results))
        return results
