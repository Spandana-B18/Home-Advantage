"""
Workstream 2 — MLS Property Search Assistant.
Call render() from app.py inside the WS2 tab.

Flow:
  1. User types a natural-language query.
  2. Azure OpenAI extracts structured JSON filters.
  3. SQLClient runs a parameterised SELECT against MLSListingsTemp.
  4. Results are displayed as a table with a JSON download.

Session-state keys are prefixed with "ws2_" so they don't collide with WS1.
"""

import json

import pandas as pd
import streamlit as st

from clients.openai_client import OpenAIClient
from clients.sql_client import SQLClient
from utils.logger import get_logger

logger = get_logger(__name__)

# ── Valid field values ─────────────────────────────────────────────────────────
# TODO: Replace the placeholder lists below with the exact values from your database.
# Run these two queries in Azure Data Studio / SSMS to get the real values:
#
#   SELECT DISTINCT Status FROM MLSListingsTemp ORDER BY Status;
#   SELECT DISTINCT PropertyType FROM MLSListingsTemp ORDER BY PropertyType;
#
# Then paste each result as a quoted string in the lists below.
# The AI will use these to map user terms ("condo" → "Condominium", etc.).
#
VALID_STATUSES: list[str] = [
    "Active",
    "Pending",
    "Sold",
]

# PropertyType is intentionally left empty.
# The database has 500+ variants across MLS feeds ("Single Family Residence",
# "SFR", "1 - Single Family", etc.) so exact matching is not feasible.
# Instead, the AI extracts a short core term and the SQL query uses LIKE.
# See the system prompt note below — the AI is told to output a core term only.
VALID_PROPERTY_TYPES: list[str] = []

# ── Display column order for the results table ────────────────────────────────
# Must match column names in MLSListingsTemp. Description is shown separately.
# Note: there is no City column — city is part of the Address string.
_DISPLAY_COLUMNS = [
    "ListPrice", "Beds", "Baths", "Size", "PropertyType", "ListingType",
    "Status", "Address", "Area", "County", "Subdivision", "Style",
    "YearBuilt", "NewConstruction", "DaysOnMarket",
    "ListingAgent", "ListingOffice", "ListingDate",
]

# Friendlier header labels for the dataframe — keys are DB column names.
_COLUMN_LABELS = {
    "ListPrice":      "List Price ($)",
    "Size":           "Sqft",
    "YearBuilt":      "Year Built",
    "NewConstruction": "New Const.",
    "DaysOnMarket":   "Days on Mkt",
    "PropertyType":   "Type",
    "ListingType":    "Listing Type",
    "ListingAgent":   "Agent",
    "ListingOffice":  "Office",
    "ListingDate":    "Listed",
    "Subdivision":    "Subdivision",
}


def render() -> None:
    """Render the Property Search Assistant workstream."""

    # ── Sidebar ───────────────────────────────────────────────────────────────
    with st.sidebar:
        st.divider()
        st.header("Property Search")
        st.markdown(
            "**How it works**\n"
            "1. Type a natural-language description\n"
            "2. Azure OpenAI extracts structured filters\n"
            "3. Matching listings are fetched from Azure SQL\n\n"
            "*Descriptive requirements (e.g. 'mountain views', 'open floor plan') "
            "are captured and shown, but not yet used for filtering — "
            "Azure AI Search integration is a future step.*"
        )

    # ── Search input ──────────────────────────────────────────────────────────
    st.subheader("MLS Property Search")

    query = st.text_input(
        "Describe the property you're looking for:",
        placeholder=(
            "e.g. 3 bedroom house in Austin under $500k, built after 2000, "
            "at least 2 car garage"
        ),
        key="ws2_query_input",
    )

    search_clicked = st.button("Search", type="primary", key="ws2_search_btn")

    if search_clicked:
        if not query.strip():
            st.warning("Please describe the property you're looking for.")
            return

        # Clear previous results before a new search so stale data isn't shown.
        st.session_state.pop("ws2_filters", None)
        st.session_state.pop("ws2_results", None)

        with st.status("Searching…", expanded=True) as status:
            try:
                # ── Step 1: Extract filters via Azure OpenAI ──────────────────
                st.write("**[1/2]** Extracting structured filters from your query…")
                openai_client = OpenAIClient()
                filters = openai_client.extract_search_filters(
                    query,
                    valid_statuses=VALID_STATUSES,
                    valid_property_types=VALID_PROPERTY_TYPES,
                )
                active_filters = {k: v for k, v in filters.items() if v is not None}
                st.write(
                    f"Filters extracted — **{len(active_filters)}** active filter(s)."
                )

                # ── Step 2: Query Azure SQL ───────────────────────────────────
                st.write("**[2/2]** Querying MLS database (TOP 50)…")
                sql_client = SQLClient()
                results = sql_client.search_listings(filters)
                st.write(f"Found **{len(results)}** listing(s).")

                st.session_state["ws2_filters"] = filters
                st.session_state["ws2_results"] = results
                status.update(label="Search complete!", state="complete")

            except Exception as e:
                status.update(label="Search failed.", state="error")
                st.error(str(e))
                logger.exception("WS2 search error: %s", e)
                return

    # ── Extracted filters panel ───────────────────────────────────────────────
    # Always read from session state so results persist across Streamlit rerenders.
    filters: dict | None = st.session_state.get("ws2_filters")
    results: list | None = st.session_state.get("ws2_results")

    if filters is not None:
        st.divider()

        with st.expander("Extracted filters (JSON) — for debugging", expanded=False):
            st.json(filters)

        # Alert the user if a qualitative requirement was captured but not yet filtered.
        if filters.get("semantic_query"):
            st.info(
                f"Qualitative requirement captured: *\"{filters['semantic_query']}\"* — "
                "this is not yet applied as a filter. "
                "Azure AI Search integration will handle it in a future update."
            )

    # ── Results table ─────────────────────────────────────────────────────────
    if results is not None:
        st.divider()
        st.subheader(f"Results — {len(results)} listing(s)")

        if not results:
            st.info(
                "No listings matched your criteria. "
                "Try broadening the search (remove a filter, widen the price range, etc.)."
            )
            return

        df = pd.DataFrame(results)

        # Only keep columns that actually came back from the DB.
        display_cols = [c for c in _DISPLAY_COLUMNS if c in df.columns]

        # Rename columns to friendlier labels without modifying the underlying df.
        display_df = df[display_cols].rename(
            columns={k: v for k, v in _COLUMN_LABELS.items() if k in df.columns}
        )

        st.dataframe(display_df, use_container_width=True, hide_index=True)

        # Show listing descriptions in a collapsible section to keep the table clean.
        if "Description" in df.columns:
            descriptions = df[df["Description"].notna() & (df["Description"] != "")]
            if not descriptions.empty:
                with st.expander(f"View descriptions ({len(descriptions)} listing(s))"):
                    for _, row in descriptions.iterrows():
                        address = row.get("Address") or ""
                        prop_type = row.get("PropertyType") or ""
                        price = row.get("ListPrice")
                        price_str = f"${price:,.0f}" if price is not None else ""
                        beds = row.get("Beds")
                        beds_str = f"{int(beds)} bd" if beds is not None else ""
                        st.markdown(
                            f"**{price_str} — {address}** | {prop_type} {beds_str}"
                        )
                        st.markdown(str(row["Description"]))
                        st.divider()

        # ── Download button ───────────────────────────────────────────────────
        # Convert the results list to JSON, coercing any non-serializable DB types
        # (e.g. datetime, Decimal) to strings via the default= hook.
        json_str = json.dumps(results, indent=2, ensure_ascii=False, default=str)
        st.download_button(
            label="⬇ Download Results (JSON)",
            data=json_str,
            file_name="mls_search_results.json",
            mime="application/json",
            key="ws2_dl_results",
        )
