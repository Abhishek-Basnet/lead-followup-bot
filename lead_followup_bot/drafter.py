"""Turns a scored lead into a draft follow-up message.

Live mode calls the Claude API. If no ANTHROPIC_API_KEY is set — or the
call fails for any reason (network, rate limit, bad key) — it falls back
to a template draft instead of crashing the run. A demo that dies mid-run
because of a flaky API call is worse than one that's occasionally generic.
"""

import os
from typing import Optional, TypedDict

from .models import Lead

MODEL = "claude-sonnet-5"

SYSTEM_PROMPT = (
    "You are a sales development rep drafting a short, warm, non-pushy "
    "follow-up email to a lead who has gone quiet. Reference their "
    "specific interest by name, keep it under 90 words, sound like a "
    "person and not a template, and end with one low-friction question. "
    "No em dashes, no hype words, no exclamation points. Output only the "
    "email body, no subject line."
)


class DraftResult(TypedDict):
    draft: str
    mode: str  # "live" | "mock" | "mock-fallback"
    error: Optional[str]


def _mock_draft(lead: Lead) -> str:
    first_name = lead.name.split()[0]
    if lead.status == "new":
        return (
            f"Hi {first_name},\n\n"
            f"Thanks for reaching out about {lead.interest.lower()}. "
            f"Happy to walk through how it'd work for {lead.company or 'your team'} "
            f"— do you have 15 minutes this week?\n\n"
            f"Best"
        )
    return (
        f"Hi {first_name},\n\n"
        f"Wanted to check back in on {lead.interest.lower()} — still on your radar? "
        f"Happy to answer anything or grab 15 minutes this week if useful.\n\n"
        f"No worries either way"
    )


def draft_followup(lead: Lead) -> DraftResult:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return {"draft": _mock_draft(lead), "mode": "mock", "error": None}

    try:
        import anthropic

        client = anthropic.Anthropic()
        user_prompt = (
            f"Lead name: {lead.name}\n"
            f"Company: {lead.company or 'n/a'}\n"
            f"Interested in: {lead.interest}\n"
            f"Lead source: {lead.source}\n"
            f"Status: {lead.status} "
            f"({lead.days_since_contact if lead.days_since_contact is not None else 'never'} "
            f"days since last contact)\n"
            f"Notes: {lead.notes}\n\n"
            f"Draft the follow-up email."
        )
        response = client.messages.create(
            model=MODEL,
            max_tokens=300,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = "".join(
            block.text for block in response.content if block.type == "text"
        )
        return {"draft": text.strip(), "mode": "live", "error": None}

    except Exception as exc:  # noqa: BLE001 — any failure should degrade, not crash
        return {"draft": _mock_draft(lead), "mode": "mock-fallback", "error": str(exc)}
