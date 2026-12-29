"""Classifies leads by how urgently they need a follow-up.

Thresholds are simple named constants (overridable via STALE_AFTER_DAYS and
COLD_AFTER_DAYS) so they're easy to tune per business.
"""

from datetime import date
from typing import List, Optional

from .config import get_int_env, get_today_utc
from .models import Lead

STALE_AFTER_DAYS = 7
COLD_AFTER_DAYS = 14


def _get_thresholds() -> tuple:
    stale_after = get_int_env("STALE_AFTER_DAYS", STALE_AFTER_DAYS, minimum=1)
    cold_after = get_int_env("COLD_AFTER_DAYS", COLD_AFTER_DAYS, minimum=stale_after + 1)
    return stale_after, cold_after


def score_lead(
    lead: Lead,
    today: Optional[date] = None,
    stale_after_days: Optional[int] = None,
    cold_after_days: Optional[int] = None,
) -> Lead:
    today = today or get_today_utc()
    default_stale, default_cold = _get_thresholds()
    stale_after = stale_after_days if stale_after_days is not None else default_stale
    cold_after = cold_after_days if cold_after_days is not None else default_cold

    if lead.last_contacted is None:
        lead.status = "new"
        lead.days_since_contact = None
        return lead

    # Guard against future dates in external spreadsheets producing negative counts.
    days = max(0, (today - lead.last_contacted).days)
    lead.days_since_contact = days

    if days >= cold_after:
        lead.status = "cold"
    elif days >= stale_after:
        lead.status = "stale"
    else:
        lead.status = "warm"

    return lead


def score_leads(
    leads: List[Lead],
    today: Optional[date] = None,
    stale_after_days: Optional[int] = None,
    cold_after_days: Optional[int] = None,
) -> List[Lead]:
    return [
        score_lead(
            lead,
            today=today,
            stale_after_days=stale_after_days,
            cold_after_days=cold_after_days,
        )
        for lead in leads
    ]
