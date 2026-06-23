"""
Azure OpenAI client wrapper.
"""

from __future__ import annotations
import json
import openai

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_SYSTEM_PROMPT_TEMPLATE = """
You are an expert real estate transaction document analyst.
You will receive text from a real estate transaction document formatted in Markdown (including markdown tables, headers, and layout structure). The document may be a packet of multiple forms (e.g. Purchase & Sale Agreement, Financing Addendum, Agency Disclosure). Extract fields from ALL pages and sections.

Your task is to extract the following fields and classify each one into exactly one of three categories.

Fields to extract:
{field_definitions}

Business rules you MUST follow:
{business_rules}

## OUTPUT RULES

Return ONLY a valid JSON object with exactly these three keys: extracted, blank, not_present.

- extracted: Fields that ARE present in the document AND have a value. Return as a key-value object.
- blank: Fields that ARE present in the document as a labeled field or section, but have NO value filled in. Return as an array of field name strings.
- not_present: Fields that do NOT appear anywhere in the document at all. Return as an array of field name strings.

Every field listed above MUST appear in exactly one of the three categories. Do not skip any field.

Additional formatting rules:
- Dates must be ISO 8601 format: YYYY-MM-DDT00:00:00
- Monetary values (prices, deposits, credits) must be plain numbers — no $ or commas.
- Percentage values (e.g. MLSFee) must be plain decimal numbers (e.g. 2.5 for 2.5%).
- String ID fields (e.g. MLSListingId, PropertyZip) must be returned as strings.
- Phone numbers must be normalized to NNN-NNN-NNNN format where possible.
- Do not guess or infer values — only extract what is clearly stated in the document.
- Return ONLY the JSON object — no prose, no markdown fences, no explanation.

## EXPECTED OUTPUT FORMAT

{{
  "extracted": {{
    "SalesPrice": 612500,
    "PropertyAddress": "4821 Ridgecrest Lane",
    "CustomerName1": "Paul Throckmorton"
  }},
  "blank": [
    "EscrowAgentName",
    "EscrowAgentEmail"
  ],
  "not_present": [
    "MLSName",
    "MLSFee",
    "LoanOfficerName"
  ]
}}
""".strip()


class OpenAIClient:
    def __init__(self) -> None:
        self._client = openai.AzureOpenAI(
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_key=settings.AZURE_OPENAI_KEY,
            api_version=settings.AZURE_OPENAI_API_VERSION,
        )
        logger.info("OpenAIClient initialised.")

    def extract_fields(
        self,
        raw_text: str,
        fields: list[dict],
        business_rules: list[str] | None = None,
        key_values: dict | None = None,
    ) -> dict:
        system_prompt = _build_system_prompt(fields, business_rules or [])
        user_content = _build_user_message(raw_text, key_values or {})
        logger.info("Extracting %d fields from %d chars of document text.", len(fields), len(raw_text))
        response = self._client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        result = json.loads(response.choices[0].message.content)

        for key in ("extracted", "blank", "not_present"):
            if key not in result:
                logger.warning("Response missing expected key: %s", key)
                result.setdefault(key, {} if key == "extracted" else [])

        logger.info(
            "Extraction complete — extracted: %d, blank: %d, not_present: %d",
            len(result.get("extracted", {})),
            len(result.get("blank", [])),
            len(result.get("not_present", [])),
        )
        return result

    def extract_search_filters(
        self,
        query: str,
        valid_statuses: list[str] | None = None,
        valid_property_types: list[str] | None = None,
    ) -> dict:
        """
        Extract structured MLS search filters from a natural-language query.

        Returns a dict with keys: beds_min, baths_min, price_min, price_max,
        property_type, status, year_built_min, days_on_market_max, sqft_min,
        lot_size_min, city, listing_agent, listing_office, semantic_query.
        All values are None when not mentioned by the user.
        """
        system_prompt = _build_search_filter_prompt(
            valid_statuses or [],
            valid_property_types or [],
        )
        logger.info("Extracting search filters from query (first 120 chars): %s", query[:120])
        response = self._client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": query},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        filters = json.loads(response.choices[0].message.content)
        logger.info("Search filters extracted: %s", json.dumps(filters))
        return filters


# ── Workstream 2 — Property Search filter extraction ─────────────────────────

_SEARCH_FILTER_PROMPT_TEMPLATE = """
You are a real estate property search assistant.

Given a natural-language property search query, extract structured search filters as a JSON object.

Return ONLY a valid JSON object with exactly these keys (use null for anything not specified):
{{
  "beds_min": <integer or null>,
  "baths_min": <number or null>,
  "price_min": <integer or null>,
  "price_max": <integer or null>,
  "property_type": <string or null>,
  "status": <string or null>,
  "year_built_min": <integer or null>,
  "year_built_max": <integer or null>,
  "days_on_market_max": <integer or null>,
  "sqft_min": <number or null>,
  "lot_size_min": <number or null>,
  "city": <string or null>,
  "listing_agent": <string or null>,
  "listing_office": <string or null>,
  "semantic_query": <string or null>
}}

VALID VALUES FOR status (use exactly one of these, or null if not specified):
{valid_statuses}

VALID VALUES FOR property_type (use exactly one of these, or null if not specified):
{valid_property_types}

EXTRACTION RULES:
- beds_min: integer minimum bedrooms ("3 bed", "at least 4 bedrooms", "3+")
- baths_min: decimal minimum bathrooms ("2 bath", "2.5 bathrooms", "at least 2 full baths")
- price_min / price_max: plain integers, no $ sign or commas
    "under $500k"              → price_max: 500000
    "between $300k and $500k"  → price_min: 300000, price_max: 500000
    "at least $200,000"        → price_min: 200000
    "max $750k"                → price_max: 750000
- sqft_min: minimum square footage as a plain number ("2000 sqft", "at least 1,500 sq ft")
- lot_size_min: minimum lot size in acres as a decimal (0.5 for "half acre lot")
- year_built_min: integer year ("built after 2000", "newer construction", "2010 or newer")
- year_built_max: integer year ("built before 1990", "older homes", "pre-1980")
- days_on_market_max: integer days
    "recently listed" or "new listings" → 14
    "listed in the last 30 days"        → 30
- city: exact city name extracted from "in Austin", "near Dallas", "Austin TX", etc.
- listing_agent / listing_office: only when the user names a specific person or brokerage
- semantic_query: qualitative requirements that the above numeric/text filters cannot capture
    Examples: "open floor plan", "mountain views", "near top schools", "renovated kitchen"
    Store the relevant phrase as-is; return null if nothing qualitative is mentioned.
- property_type: extract a short core term — the database has 500+ format variants per MLS
    feed so the query uses LIKE matching (your value becomes a substring search).
    Output the simplest term that appears as a substring across all variant spellings:
    "condo" / "condominium"               → "condo"
    "house" / "home" / "single family"    → "Single Family"
    "townhouse" / "townhome"              → "Town"
    "multi-family" / "multifamily"        → "Multi-Family"
    "duplex"                              → "Duplex"
    "triplex"                             → "Triplex"
    "manufactured home" / "mobile home"   → "Manuf"
    "land" / "lot" / "acreage"            → "Land"
    "farm" / "ranch"                      → "Farm"
    "commercial"                          → "Commercial"
    Return null if the user did not specify a property type.
- status: map user terms to the valid list exactly (Status has clean, consistent values).
    "for sale" / "available" → "Active"
    "under contract" / "in escrow" → "Pending"
    "closed" / "sold" → "Sold"
    Return null if not mentioned.
- Return ONLY the JSON object — no prose, no markdown fences, no explanation.
""".strip()


def _build_search_filter_prompt(
    valid_statuses: list[str],
    valid_property_types: list[str],
) -> str:
    """Format the filter-extraction system prompt with the valid-value lists."""
    if valid_statuses:
        statuses_block = "\n".join(f"  - {s}" for s in valid_statuses)
    else:
        # Placeholder shown to the model when the list hasn't been populated yet
        statuses_block = (
            "  [Not configured — edit VALID_STATUSES in workstreams/ws2_property_search.py]"
        )

    if valid_property_types:
        types_block = "\n".join(f"  - {t}" for t in valid_property_types)
    else:
        types_block = (
            "  [Not configured — edit VALID_PROPERTY_TYPES in workstreams/ws2_property_search.py]"
        )

    return _SEARCH_FILTER_PROMPT_TEMPLATE.format(
        valid_statuses=statuses_block,
        valid_property_types=types_block,
    )


def _build_user_message(raw_text: str, key_values: dict) -> str:
    parts = []
    if key_values:
        kv_lines = "\n".join(f"  {k}: {v}" for k, v in key_values.items() if v is not None and v != "")
        if kv_lines:
            parts.append(
                "The document analyzer has already identified the following key-value pairs. "
                "Use these as high-confidence anchors when extracting fields — they map "
                "directly to labeled fields found in the document:\n\n"
                f"[PRE-EXTRACTED KEY-VALUE PAIRS]\n{kv_lines}"
            )
    parts.append(f"[FULL DOCUMENT TEXT]\n{raw_text}")
    return "\n\n".join(parts)


def _build_system_prompt(fields: list[dict], business_rules: list[str]) -> str:
    if not fields:
        field_block = "  [No fields defined — populate fields_config.json]"
    else:
        field_block = "\n".join(
            f"  - {f['name']} ({f.get('type', 'string')}): {f.get('description', '')}"
            for f in fields
        )

    if not business_rules:
        rules_block = "  [No business rules defined]"
    else:
        rules_block = "\n".join(f"  - {rule}" for rule in business_rules)

    return _SYSTEM_PROMPT_TEMPLATE.format(
        field_definitions=field_block,
        business_rules=rules_block,
    )