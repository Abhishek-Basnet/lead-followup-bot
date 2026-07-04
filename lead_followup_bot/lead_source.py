"""Where leads come from.

The agent never talks to a data source directly — it only knows about the
LeadSource interface. That's what makes the "upgrade to Google Sheets /
Airtable later" step a one-line swap in agent.py instead of a rewrite.
"""

from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path
from typing import List
import json

from .models import Lead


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
        raw = json.loads(self.path.read_text())
        leads = []
        for item in raw:
            last_contacted_raw = item.get("last_contacted")
            leads.append(
                Lead(
                    id=item["id"],
                    name=item["name"],
                    email=item["email"],
                    company=item.get("company"),
                    source=item.get("source", "Unknown"),
                    interest=item.get("interest", ""),
                    last_contacted=(
                        date.fromisoformat(last_contacted_raw)
                        if last_contacted_raw
                        else None
                    ),
                    notes=item.get("notes", ""),
                )
            )
        return leads


class GoogleSheetsLeadSource(LeadSource):
    """Alternate upgrade path: direct API access via a service account,
    no MCP server involved.

    pip install gspread google-auth

    Sketch:
        import gspread
        gc = gspread.service_account(filename=self.credentials_path)
        rows = gc.open_by_key(self.sheet_id).sheet1.get_all_records()
        # map each row's columns onto Lead(...) the same way
        # LocalFileLeadSource maps JSON keys today.

    Use this instead of MCPGoogleSheetsLeadSource if you'd rather manage
    your own service-account credentials than go through an MCP server.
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
    (e.g. a Composio-hosted Google Sheets connector) instead of a local
    file.

    No sheets-specific library needed — Claude calls whatever tool the
    MCP server exposes and this class only has to make sense of the
    result, via mcp_client.call_with_mcp().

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

    def __init__(self, server_url: str, token: str, spreadsheet_ref: str):
        self.server_url = server_url
        self.token = token
        self.spreadsheet_ref = spreadsheet_ref

    def get_leads(self) -> List[Lead]:
        import json
        import re

        from .mcp_client import call_with_mcp

        result = call_with_mcp(
            server_url=self.server_url,
            server_name="google-sheets",
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=f"Read the leads from this Google Sheet: {self.spreadsheet_ref}",
            token=self.token,
            max_tokens=3000,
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

        cleaned = re.sub(r"```json|```", "", result["text"]).strip()
        try:
            rows = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Couldn't parse leads JSON from the Sheets response: {exc}\n"
                f"Raw response started with: {cleaned[:300]!r}"
            )

        leads = []
        for i, row in enumerate(rows):
            last_contacted_raw = row.get("last_contacted")
            leads.append(
                Lead(
                    id=str(row.get("id") or row.get("email") or i + 1),
                    name=row.get("name", "Unknown"),
                    email=row.get("email", ""),
                    company=row.get("company"),
                    source=row.get("source", "Google Sheets"),
                    interest=row.get("interest", ""),
                    last_contacted=(
                        date.fromisoformat(last_contacted_raw)
                        if last_contacted_raw
                        else None
                    ),
                    notes=row.get("notes", ""),
                )
            )
        return leads


class AirtableLeadSource(LeadSource):
    """Upgrade path: pull leads straight from an Airtable base.

    pip install pyairtable

    Sketch:
        from pyairtable import Table
        table = Table(self.api_key, self.base_id, self.table_name)
        records = table.all()
        # map each record["fields"] onto Lead(...) the same way
        # LocalFileLeadSource maps JSON keys today.
    """

    def __init__(self, base_id: str, table_name: str, api_key: str):
        self.base_id = base_id
        self.table_name = table_name
        self.api_key = api_key

    def get_leads(self) -> List[Lead]:
        raise NotImplementedError(
            "Not wired up yet — see the class docstring for the swap-in plan."
        )
