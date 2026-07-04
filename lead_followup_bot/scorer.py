"""Classifies leads by how urgently they need a follow-up.

Thresholds are deliberately simple and named constants so they're easy to
tune per business (a roofer's "cold" and a law firm's "cold" aren't the
same number of days).
"""

from datetime import date
from typing import List, Optional

from .models import Lead

STALE_AFTER_DAYS = 7
COLD_AFTER_DAYS = 14


def score_lead(lead: Lead, today: Optional[date] = None) -> Lead:
    today = today or date.today()

    if lead.last_contacted is None:
        lead.status = "new"
        lead.days_since_contact = None
        return lead

    days = (today - lead.last_contacted).days
    lead.days_since_contact = days

    if days >= COLD_AFTER_DAYS:
        lead.status = "cold"
    elif days >= STALE_AFTER_DAYS:
        lead.status = "stale"
    else:
        lead.status = "warm"

    return lead


def score_leads(leads: List[Lead], today: Optional[date] = None) -> List[Lead]:
    return [score_lead(lead, today) for lead in leads]
