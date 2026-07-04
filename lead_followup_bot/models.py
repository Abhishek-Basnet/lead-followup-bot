"""Core data model for the lead follow-up bot."""

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class Lead:
    """A single lead pulled from whatever CRM/source is plugged in."""

    id: str
    name: str
    email: str
    company: Optional[str]
    source: str  # e.g. "Website Form", "Referral", "Cold Outreach"
    interest: str  # what they inquired about
    last_contacted: Optional[date]  # None if never contacted
    notes: str = ""

    # Populated later by the scorer, not part of the raw source data.
    status: str = field(default="unscored")
    days_since_contact: Optional[int] = field(default=None)
