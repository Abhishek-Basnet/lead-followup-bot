"""Ties the pipeline together: fetch leads, score them, draft follow-ups
for the ones that need it, notify (log or send) each one, and write a
run summary that the dashboard renders.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import create_anthropic_client, get_int_env
from .drafter import draft_followup
from .lead_source import LeadSource, LocalFileLeadSource, MCPGoogleSheetsLeadSource
from .notifier import LogNotifier, MCPGmailNotifier, Notifier
from .scorer import score_leads

# Which statuses get a drafted follow-up this run. "warm" leads were
# touched recently and are deliberately left alone.
NEEDS_FOLLOWUP = {"new", "stale", "cold"}


def _select_lead_source(
    leads_path: str, client: Optional[object] = None
) -> Tuple[LeadSource, List[str]]:
    """Local file by default. Switches to live Google Sheets via MCP only
    when all three settings are present; warns if partially configured."""
    warnings: List[str] = []
    server_url = os.environ.get("MCP_SHEETS_SERVER_URL", "").strip()
    token = os.environ.get("MCP_SHEETS_TOKEN", "").strip()
    spreadsheet_ref = os.environ.get("LEADS_SPREADSHEET", "").strip()

    configured = {
        "MCP_SHEETS_SERVER_URL": server_url,
        "MCP_SHEETS_TOKEN": token,
        "LEADS_SPREADSHEET": spreadsheet_ref,
    }
    if all(configured.values()):
        return MCPGoogleSheetsLeadSource(server_url, token, spreadsheet_ref, client=client), warnings

    if any(configured.values()):
        missing = [k for k, v in configured.items() if not v]
        warnings.append(
            f"Google Sheets MCP is partially configured (missing {', '.join(missing)}); "
            "falling back to local leads file."
        )
    return LocalFileLeadSource(leads_path), warnings


def _select_notifier(
    dry_run: bool = False, client: Optional[object] = None
) -> Tuple[Notifier, List[str]]:
    """Log-only by default. Switches to Gmail via MCP only when server,
    token, AND ENABLE_LIVE_SEND=true are set and dry_run is False."""
    warnings: List[str] = []
    server_url = os.environ.get("MCP_GMAIL_SERVER_URL", "").strip()
    token = os.environ.get("MCP_GMAIL_TOKEN", "").strip()
    live_flag_raw = os.environ.get("ENABLE_LIVE_SEND", "").strip()
    live_send = live_flag_raw.lower() == "true"

    if live_flag_raw and live_flag_raw.lower() not in {"true", "false"}:
        warnings.append(
            f"ENABLE_LIVE_SEND={live_flag_raw!r} is ignored (expected 'true' or 'false')."
        )

    if dry_run:
        if server_url and token and live_send:
            warnings.append("Dry-run mode active: live Gmail sending is suppressed.")
        return LogNotifier(), warnings

    if server_url and token and live_send:
        return MCPGmailNotifier(server_url, token, client=client), warnings

    if any((server_url, token, live_send)):
        missing = []
        if not server_url:
            missing.append("MCP_GMAIL_SERVER_URL")
        if not token:
            missing.append("MCP_GMAIL_TOKEN")
        if not live_send:
            missing.append("ENABLE_LIVE_SEND=true")
        warnings.append(
            f"Gmail MCP is partially configured (missing {', '.join(missing)}); "
            "logging drafts instead of sending."
        )
    return LogNotifier(), warnings


def _load_sent_log(path: Optional[str]) -> Dict[str, str]:
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_sent_log(path: Optional[str], sent_log: Dict[str, str]) -> None:
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sent_log, indent=2, sort_keys=True), encoding="utf-8")


def _within_cooldown(email: str, sent_log: Dict[str, str], cooldown_days: int, now_utc: datetime) -> bool:
    if cooldown_days <= 0 or not email:
        return False
    prev = sent_log.get(email.strip().lower())
    if not prev:
        return False
    try:
        last_sent = datetime.fromisoformat(prev.replace("Z", "+00:00"))
        if last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        return (now_utc - last_sent).days < cooldown_days
    except ValueError:
        return False


def run_agent(
    leads_path: str,
    output_path: Optional[str] = None,
    today: Optional[str] = None,
    dry_run: bool = False,
    max_workers: int = 4,
    sent_log_path: Optional[str] = None,
    cooldown_days: Optional[int] = None,
    client: Optional[object] = None,
) -> dict:
    today_date = date.fromisoformat(today) if today else None
    now_utc = datetime.now(timezone.utc)
    effective_cooldown = (
        cooldown_days
        if cooldown_days is not None
        else get_int_env("SEND_COOLDOWN_DAYS", 0, minimum=0)
    )

    warnings: List[str] = []
    shared_client = client if client is not None else create_anthropic_client()

    source, src_warnings = _select_lead_source(leads_path, client=shared_client)
    notifier, notif_warnings = _select_notifier(dry_run=dry_run, client=shared_client)
    warnings.extend(src_warnings)
    warnings.extend(notif_warnings)

    if (
        isinstance(source, LocalFileLeadSource)
        and isinstance(notifier, MCPGmailNotifier)
    ):
        warnings.append(
            "Live Gmail sending is enabled against a local leads file — verify "
            "all recipient emails before running."
        )

    sent_log = _load_sent_log(sent_log_path)

    leads = source.get_leads()
    leads = score_leads(leads, today_date)

    def _process_lead(lead):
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
            "subject": None,
            "draft": None,
            "draft_mode": None,
            "draft_error": None,
            "sent": None,
            "sent_channel": None,
            "send_error": None,
        }

        if lead.status not in NEEDS_FOLLOWUP:
            return entry, None

        if _within_cooldown(lead.email, sent_log, effective_cooldown, now_utc):
            entry["action"] = "cooldown-skipped"
            return entry, None

        result = draft_followup(lead, client=shared_client)
        entry["action"] = "drafted"
        entry["subject"] = result["subject"]
        entry["draft"] = result["draft"]
        entry["draft_mode"] = result["mode"]
        entry["draft_error"] = result["error"]

        notify_result = notifier.send(lead, result["draft"], subject=result["subject"])
        entry["sent"] = bool(notify_result.get("sent", False))
        entry["sent_channel"] = notify_result.get("channel")
        entry["send_error"] = notify_result.get("error")

        sent_key = lead.email.strip().lower() if entry["sent"] and lead.email else None
        return entry, sent_key

    worker_count = max(1, min(max_workers, len(leads) or 1))
    if worker_count == 1 or len(leads) <= 1:
        processed = [_process_lead(lead) for lead in leads]
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            processed = list(pool.map(_process_lead, leads))

    lead_results = []
    sent_ts = now_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
    updated_sent_log = False
    for entry, sent_key in processed:
        lead_results.append(entry)
        if sent_key:
            sent_log[sent_key] = sent_ts
            updated_sent_log = True

    if updated_sent_log:
        _save_sent_log(sent_log_path, sent_log)

    counts = {status: 0 for status in ["new", "warm", "stale", "cold"]}
    for entry in lead_results:
        counts[entry["status"]] += 1

    run_summary = {
        "run_at": sent_ts,
        "total_leads": len(lead_results),
        "counts": counts,
        "drafted_count": sum(1 for e in lead_results if e["action"] == "drafted"),
        "fallback_count": sum(1 for e in lead_results if e["draft_mode"] == "mock-fallback"),
        "sent_count": sum(1 for e in lead_results if e["sent"]),
        "send_failed_count": sum(
            1 for e in lead_results if e["sent_channel"] == "log-fallback"
        ),
        "cooldown_skipped_count": sum(
            1 for e in lead_results if e["action"] == "cooldown-skipped"
        ),
        "dry_run": dry_run,
        "warnings": warnings,
        "lead_source_mode": source.__class__.__name__,
        "notifier_mode": notifier.__class__.__name__,
        "leads": lead_results,
    }

    for warning in warnings:
        print(f"[WARN] {warning}")

    out_path = Path(output_path) if output_path else None
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(run_summary, indent=2), encoding="utf-8")

    return run_summary
