"""Ties the pipeline together: fetch leads, score them, draft follow-ups
for the ones that need it, notify (log or send) each one, and write a
run summary that the dashboard renders.
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from .drafter import draft_followup
from .lead_source import LeadSource, LocalFileLeadSource, MCPGoogleSheetsLeadSource
from .notifier import LogNotifier, MCPGmailNotifier, Notifier
from .scorer import score_leads

# Which statuses get a drafted follow-up this run. "warm" leads were
# touched recently and are deliberately left alone.
NEEDS_FOLLOWUP = {"new", "stale", "cold"}


def _select_lead_source(leads_path: str) -> LeadSource:
    """Local file by default. Switches to a live Google Sheet via MCP
    only when all three of its settings are present -- a half-configured
    integration should never silently activate."""
    server_url = os.environ.get("MCP_SHEETS_SERVER_URL")
    token = os.environ.get("MCP_SHEETS_TOKEN")
    spreadsheet_ref = os.environ.get("LEADS_SPREADSHEET")

    if server_url and token and spreadsheet_ref:
        return MCPGoogleSheetsLeadSource(server_url, token, spreadsheet_ref)
    return LocalFileLeadSource(leads_path)


def _select_notifier() -> Notifier:
    """Log-only by default. Switches to actually sending through Gmail
    via MCP only when the server/token AND an explicit ENABLE_LIVE_SEND
    flag are set -- a double opt-in, since this one sends real email to
    real inboxes instead of just reading data."""
    server_url = os.environ.get("MCP_GMAIL_SERVER_URL")
    token = os.environ.get("MCP_GMAIL_TOKEN")
    live_send = os.environ.get("ENABLE_LIVE_SEND", "").strip().lower() == "true"

    if server_url and token and live_send:
        return MCPGmailNotifier(server_url, token)
    return LogNotifier()


def run_agent(
    leads_path: str, output_path: Optional[str] = None, today: Optional[str] = None
) -> dict:
    from datetime import date

    today_date = date.fromisoformat(today) if today else None

    source = _select_lead_source(leads_path)
    notifier = _select_notifier()

    leads = source.get_leads()
    leads = score_leads(leads, today_date)

    lead_results = []
    for lead in leads:
        entry = {
            "id": lead.id,
            "name": lead.name,
            "email": lead.email,
            "company": lead.company,
            "source": lead.source,
            "interest": lead.interest,
            "notes": lead.notes,
            "last_contacted": lead.last_contacted.isoformat()
            if lead.last_contacted
            else None,
            "days_since_contact": lead.days_since_contact,
            "status": lead.status,
            "action": "skipped",
            "draft": None,
            "draft_mode": None,
            "sent": None,
            "sent_channel": None,
        }

        if lead.status in NEEDS_FOLLOWUP:
            result = draft_followup(lead)
            entry["action"] = "drafted"
            entry["draft"] = result["draft"]
            entry["draft_mode"] = result["mode"]

            notify_result = notifier.send(lead, result["draft"])
            entry["sent"] = notify_result.get("sent", False)
            entry["sent_channel"] = notify_result.get("channel")

        lead_results.append(entry)

    counts = {status: 0 for status in ["new", "warm", "stale", "cold"]}
    for entry in lead_results:
        counts[entry["status"]] += 1

    run_summary = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "total_leads": len(lead_results),
        "counts": counts,
        "drafted_count": sum(1 for e in lead_results if e["action"] == "drafted"),
        "sent_count": sum(1 for e in lead_results if e["sent"]),
        "lead_source_mode": source.__class__.__name__,
        "notifier_mode": notifier.__class__.__name__,
        "leads": lead_results,
    }

    out_path = Path(output_path) if output_path else None
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(run_summary, indent=2))

    return run_summary
