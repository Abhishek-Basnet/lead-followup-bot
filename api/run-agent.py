"""Vercel Python Function: POST /api/run-agent

This is the same pipeline run.py runs at build time — score leads, draft
follow-ups, return a summary — except this executes on demand, per
request, so the "Run Agent Now" button in the dashboard triggers a real
run instead of replaying a cached one.

Vercel's Python runtime deploys any .py file under /api that defines a
`handler` class as its own serverless function. See:
https://vercel.com/docs/functions/runtimes/python
"""

from http.server import BaseHTTPRequestHandler
import json
import os
import sys

# Belt-and-suspenders path setup: explicitly add the project root to
# sys.path rather than relying on the working directory, so the sibling
# lead_followup_bot package always imports cleanly no matter how Vercel
# invokes this file.
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from lead_followup_bot.agent import run_agent  # noqa: E402

LEADS_PATH = os.path.join(ROOT_DIR, "data", "leads.json")


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            # output_path=None: nothing to persist here, the deployed
            # function's filesystem is read-only outside /tmp anyway —
            # the summary goes straight back over HTTP instead.
            summary = run_agent(LEADS_PATH, output_path=None)
            self._respond(200, summary)
        except Exception as exc:  # noqa: BLE001 — always return JSON, never a bare 500 HTML page
            self._respond(500, {"error": str(exc)})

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
        # Same-origin in normal use — the dashboard and this function
        # ship in one Vercel deployment — but permissive headers make it
        # painless to hit the deployed endpoint from anywhere else too
        # (e.g. testing with curl, or a separately-hosted frontend).
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
