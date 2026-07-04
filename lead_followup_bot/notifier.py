"""What happens to a draft once it's written.

Same pattern as lead_source.py: the agent only knows about the Notifier
interface, so going from "log it" to "actually send it" is a one-line
swap, not a rewrite.
"""

from abc import ABC, abstractmethod

from .models import Lead


class Notifier(ABC):
    @abstractmethod
    def send(self, lead: Lead, draft: str) -> dict:
        raise NotImplementedError


class LogNotifier(Notifier):
    """Current mode: draft and log only. Nothing is actually emailed."""

    def send(self, lead: Lead, draft: str) -> dict:
        print(f"[DRAFTED] -> {lead.name} <{lead.email}> ({lead.status})")
        print(draft)
        print("-" * 40)
        return {"channel": "log", "sent": False}


class MCPGmailNotifier(Notifier):
    """Sends the follow-up for real, through a remote MCP server (e.g. a
    Composio-hosted Gmail connector) instead of just logging it.

    Falls back to logging — same behavior as LogNotifier — if the MCP
    call fails or doesn't actually invoke a tool, for the same reason
    drafter.py falls back to a template: a demo that dies mid-run because
    of a flaky external call is worse than one that's occasionally
    conservative.
    """

    SYSTEM_PROMPT = (
        "You have access to a Gmail tool via MCP. Send exactly one email "
        "using it. Do not ask for confirmation and do not describe what "
        "you're about to do — just send it, then briefly confirm."
    )

    def __init__(self, server_url: str, token: str):
        self.server_url = server_url
        self.token = token

    def send(self, lead: Lead, draft: str) -> dict:
        from .mcp_client import call_with_mcp

        subject = f"Following up, {lead.name.split()[0]}"
        prompt = (
            f"Send an email to {lead.email} with subject \"{subject}\" "
            f"and this exact body:\n\n{draft}"
        )
        result = call_with_mcp(
            server_url=self.server_url,
            server_name="gmail",
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=prompt,
            token=self.token,
            max_tokens=500,
        )

        if result["error"] or not result["tool_calls"] or result["tool_errors"]:
            reason = (
                result["error"]
                or "; ".join(result["tool_errors"])
                or "Claude didn't call a send-email tool"
            )
            print(f"[GMAIL SEND FAILED — logging instead] -> {lead.name} <{lead.email}>")
            print(f"  reason: {reason}")
            print(draft)
            print("-" * 40)
            return {"channel": "log-fallback", "sent": False, "error": reason}

        print(f"[EMAIL SENT via Gmail MCP] -> {lead.name} <{lead.email}>")
        return {"channel": "gmail-mcp", "sent": True}


class ResendNotifier(Notifier):
    """Upgrade path: actually send via Resend.

    pip install resend, set RESEND_API_KEY

    Sketch:
        import resend
        resend.api_key = self.api_key
        resend.Emails.send({
            "from": self.from_address,
            "to": lead.email,
            "subject": f"Following up, {lead.name.split()[0]}",
            "text": draft,
        })
    """

    def __init__(self, api_key: str, from_address: str):
        self.api_key = api_key
        self.from_address = from_address

    def send(self, lead: Lead, draft: str) -> dict:
        raise NotImplementedError(
            "Not wired up yet — see the class docstring for the swap-in plan."
        )


class SendGridNotifier(Notifier):
    """Upgrade path: actually send via SendGrid.

    pip install sendgrid, set SENDGRID_API_KEY

    Sketch:
        from sendgrid import SendGridAPIClient
        from sendgrid.helpers.mail import Mail
        message = Mail(from_email=self.from_address, to_emails=lead.email,
                        subject=f"Following up, {lead.name.split()[0]}",
                        plain_text_content=draft)
        SendGridAPIClient(self.api_key).send(message)
    """

    def __init__(self, api_key: str, from_address: str):
        self.api_key = api_key
        self.from_address = from_address

    def send(self, lead: Lead, draft: str) -> dict:
        raise NotImplementedError(
            "Not wired up yet — see the class docstring for the swap-in plan."
        )
