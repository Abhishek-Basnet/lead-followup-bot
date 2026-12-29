"""Vercel Python Function: POST /api/run-agent

Executes the same lead follow-up pipeline on demand, with bearer-token
auth support (RUN_AGENT_SECRET), allowlisted CORS (ALLOWED_ORIGINS), safe
default refusal of unauthenticated live email sends, and sanitized errors.
"""

import hmac
from http.server import BaseHTTPRequestHandler
import json
import os
import sys
import traceback
from typing import Optional

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from lead_followup_bot.agent import run_agent  # noqa: E402

LEADS_PATH = os.path.join(ROOT_DIR, "data", "leads.json")


def _allowed_origin(origin: Optional[str]) -> Optional[str]:
    if not origin:
        return None
    raw = os.environ.get("ALLOWED_ORIGINS", "").strip()
    if not raw:
        return None
    allowlist = {item.strip() for item in raw.split(",") if item.strip()}
    return origin if origin in allowlist else None


def _is_authorized(auth_header: Optional[str]) -> bool:
    secret = os.environ.get("RUN_AGENT_SECRET", "").strip()
    if not secret:
        return True
    if not auth_header or not auth_header.startswith("Bearer "):
        return False
    provided = auth_header[len("Bearer ") :].strip()
    return hmac.compare_digest(provided, secret)


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not _is_authorized(self.headers.get("Authorization")):
            self._respond(401, {"error": "Unauthorized. Provide a valid Bearer token."})
            return

        dry_run = False
        try:
            content_length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            content_length = 0

        if content_length > 0:
            raw_body = self.rfile.read(content_length)
            try:
                body = json.loads(raw_body.decode("utf-8"))
                if isinstance(body, dict) and isinstance(body.get("dry_run"), bool):
                    dry_run = body["dry_run"]
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._respond(400, {"error": "Request body must be valid JSON."})
                return

        # Safety net: never allow unauthenticated HTTP requests to trigger live emails.
        forced_dry_run_warning = None
        secret_set = bool(os.environ.get("RUN_AGENT_SECRET", "").strip())
        live_send = os.environ.get("ENABLE_LIVE_SEND", "").strip().lower() == "true"
        if live_send and not secret_set and not dry_run:
            dry_run = True
            forced_dry_run_warning = (
                "Live sending via POST /api/run-agent is blocked until RUN_AGENT_SECRET "
                "is configured; ran in dry-run mode instead."
            )

        try:
            summary = run_agent(LEADS_PATH, output_path=None, dry_run=dry_run)
            if forced_dry_run_warning:
                summary.setdefault("warnings", []).append(forced_dry_run_warning)
            self._respond(200, summary)
        except Exception:  # noqa: BLE001 — log details server-side, never leak internals
            traceback.print_exc(file=sys.stderr)
            self._respond(
                500,
                {"error": "Internal error running lead follow-up agent. Check server logs."},
            )

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def _respond(self, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _cors_headers(self):
        allowed = _allowed_origin(self.headers.get("Origin"))
        if allowed:
            self.send_header("Access-Control-Allow-Origin", allowed)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
