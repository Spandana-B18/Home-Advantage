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