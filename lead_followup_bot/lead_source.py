"""Where leads come from.

The agent never talks to a data source directly — it only knows about the
LeadSource interface. That's what makes the "upgrade to Google Sheets /
Airtable later" step a one-line swap in agent.py instead of a rewrite.
"""

from abc import ABC, abstractmethod
from datetime import date, datetime
import json
from pathlib import Path
import re
from typing import List, Optional

from .models import Lead

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%m-%d-%Y", "%b %d, %Y", "%B %d, %Y")


def parse_lead_date(raw) -> Optional[date]:
    """Parse common date strings safely, returning None on blank or invalid values."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw

    text = str(raw).strip()
    if not text or text.lower() in {"null", "none", "n/a", "na", "-"}:
        return None

    # ISO date or full ISO timestamp (e.g. "2026-06-30" or "2026-06-30T14:22:00Z")
    iso_candidate = text.split("T", 1)[0].split(" ", 1)[0]
    try:
        return date.fromisoformat(iso_candidate)
    except ValueError:
        pass

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    return None


def extract_json_array(text: str) -> str:
    """Extract a JSON array string from an LLM response that may include fences or prose."""
    cleaned = (text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        return fence_match.group(1)

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _row_to_lead(row: dict, index: int, default_source: str) -> Lead:
    raw_date = row.get("last_contacted")
    parsed_date = parse_lead_date(raw_date)
    if raw_date not in (None, "") and parsed_date is None:
        print(
            f"[WARN] Could not parse last_contacted={raw_date!r} for lead "
            f"{row.get('name') or index + 1}; treating as never contacted."
        )

    return Lead(
        id=str(row.get("id") or row.get("email") or index + 1).strip(),
        name=str(row.get("name") or "Unknown").strip(),
        email=str(row.get("email") or "").strip(),
        company=(str(row["company"]).strip() if row.get("company") not in (None, "") else None),
        source=str(row.get("source") or default_source).strip(),
        interest=str(row.get("interest") or "").strip(),
        last_contacted=parsed_date,
        notes=str(row.get("notes") or "").strip(),
    )


class LeadSource(ABC):
    """Anything that can hand back a list of Lead objects."""

    @abstractmethod
    def get_leads(self) -> List[Lead]:
        raise NotImplementedError


class LocalFileLeadSource(LeadSource):
    """Reads leads from a local JSON file. Today's stand-in for a real CRM."""

    def __init__(self, path: str):
        self.path = Path(path)

    def get_leads(self) -> List[Lead]:
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"Expected a JSON array of leads in {self.path}")
        return [_row_to_lead(item, i, "Unknown") for i, item in enumerate(raw)]


class GoogleSheetsLeadSource(LeadSource):
    """Alternate upgrade path: direct API access via a service account,
    no MCP server involved.

    pip install gspread google-auth
    """

    def __init__(self, sheet_id: str, credentials_path: str):
        self.sheet_id = sheet_id
        self.credentials_path = credentials_path

    def get_leads(self) -> List[Lead]:
        raise NotImplementedError(
            "Not wired up yet — see the class docstring for the swap-in plan."
        )


class MCPGoogleSheetsLeadSource(LeadSource):
    """Pulls leads from a live Google Sheet through a remote MCP server
    (e.g. a Composio-hosted Google Sheets connector) instead of a local file.

    Recommended sheet header row, so the column mapping is unambiguous:
        id, name, email, company, source, interest, last_contacted, notes
    """

    SYSTEM_PROMPT = (
        "You have access to a Google Sheets tool via MCP. Read the "
        "specified spreadsheet in full and respond with ONLY a JSON "
        "array — no prose, no markdown code fences. Each item must have "
        "exactly these keys: id, name, email, company, source, interest, "
        "last_contacted (a YYYY-MM-DD string, or null if blank), notes. "
        "Map the sheet's column headers onto these fields as best you "
        "can if they don't match exactly. Skip completely empty rows."
    )

    def __init__(
        self,
        server_url: str,
        token: str,
        spreadsheet_ref: str,
        client: Optional[object] = None,
    ):
        self.server_url = server_url
        self.token = token
        self.spreadsheet_ref = spreadsheet_ref
        self.client = client

    def get_leads(self) -> List[Lead]:
        from .mcp_client import call_with_mcp

        result = call_with_mcp(
            server_url=self.server_url,
            server_name="google-sheets",
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=f"Read the leads from this Google Sheet: {self.spreadsheet_ref}",
            token=self.token,
            max_tokens=3000,
            client=self.client,
        )

        if result["error"]:
            raise RuntimeError(f"Google Sheets MCP call failed: {result['error']}")
        if not result["tool_calls"]:
            raise RuntimeError(
                "Claude didn't call any tool on the Sheets MCP server — check "
                "that the server URL/token are correct and that it exposes a "
                "Google Sheets tool."
            )
        if result["tool_errors"]:
            raise RuntimeError(
                f"The Sheets tool reported an error: {'; '.join(result['tool_errors'])}"
            )

        cleaned = extract_json_array(result["text"])
        try:
            rows = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Couldn't parse leads JSON from the Sheets response: {exc}\n"
                f"Raw response started with: {cleaned[:300]!r}"
            ) from exc

        if not isinstance(rows, list):
            raise RuntimeError("Sheets response did not contain a JSON array of leads.")

        return [
            _row_to_lead(row, i, "Google Sheets")
            for i, row in enumerate(rows)
            if isinstance(row, dict)
        ]


class AirtableLeadSource(LeadSource):
    """Upgrade path: pull leads straight from an Airtable base.

    pip install pyairtable
    """

    def __init__(self, base_id: str, table_name: str, api_key: str):
        self.base_id = base_id
        self.table_name = table_name
        self.api_key = api_key

    def get_leads(self) -> List[Lead]:
        raise NotImplementedError(
            "Not wired up yet — see the class docstring for the swap-in plan."
        )
