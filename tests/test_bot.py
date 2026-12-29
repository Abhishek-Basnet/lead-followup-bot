"""Unit tests for lead-followup-bot (stdlib + pytest, no external API calls)."""

from datetime import date, datetime, timezone
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lead_followup_bot.agent import run_agent

ROOT = Path(__file__).resolve().parent.parent
from lead_followup_bot.config import (
    DEFAULT_MODEL,
    get_model,
    is_valid_email,
    load_dotenv,
    sanitize_header_value,
)
from lead_followup_bot.drafter import _mock_draft, _parse_draft_response, draft_followup
from lead_followup_bot.lead_source import (
    LocalFileLeadSource,
    extract_json_array,
    parse_lead_date,
)
from lead_followup_bot.models import Lead
from lead_followup_bot.notifier import LogNotifier, MCPGmailNotifier
from lead_followup_bot.report import build_dashboard, safe_embed_json
from lead_followup_bot.scorer import score_lead


def _make_lead(**overrides):
    defaults = {
        "id": "L1",
        "name": "Alex Rivera",
        "email": "alex@example.com",
        "company": "Rivera Co",
        "source": "Website Form",
        "interest": "Booking automation",
        "last_contacted": date(2026, 6, 20),
        "notes": "Asked for pricing.",
    }
    defaults.update(overrides)
    return Lead(**defaults)


def test_load_dotenv_and_precedence(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "export FOO='bar'\n"
        'BAZ="qux"\n'
        "EXISTING=from_file\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("FOO", raising=False)
    monkeypatch.delenv("BAZ", raising=False)
    monkeypatch.setenv("EXISTING", "from_env")

    assert load_dotenv(str(env_file)) is True
    assert get_model() == DEFAULT_MODEL
    assert __import__("os").environ["FOO"] == "bar"
    assert __import__("os").environ["BAZ"] == "qux"
    assert __import__("os").environ["EXISTING"] == "from_env"


def test_get_model_override(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-test-model")
    assert get_model() == "claude-test-model"


def test_email_and_header_validation():
    assert is_valid_email("user@example.com") is True
    assert is_valid_email("bad-email") is False
    assert is_valid_email("user@example.com\r\nBcc: evil@x.com") is False
    assert sanitize_header_value("Hello\r\nWorld\t!") == "Hello World !"


def test_score_lead_boundaries_and_future_clamping():
    today = date(2026, 7, 2)

    assert score_lead(_make_lead(last_contacted=None), today).status == "new"

    future = score_lead(_make_lead(last_contacted=date(2026, 7, 10)), today)
    assert future.status == "warm"
    assert future.days_since_contact == 0

    warm = score_lead(_make_lead(last_contacted=date(2026, 6, 26)), today)
    assert warm.status == "warm" and warm.days_since_contact == 6

    stale = score_lead(_make_lead(last_contacted=date(2026, 6, 25)), today)
    assert stale.status == "stale" and stale.days_since_contact == 7

    cold = score_lead(_make_lead(last_contacted=date(2026, 6, 18)), today)
    assert cold.status == "cold" and cold.days_since_contact == 14


def test_parse_lead_date_and_extract_json_array():
    assert parse_lead_date("2026-06-30") == date(2026, 6, 30)
    assert parse_lead_date("2026-06-30T14:22:00Z") == date(2026, 6, 30)
    assert parse_lead_date("06/30/2026") == date(2026, 6, 30)
    assert parse_lead_date("N/A") is None
    assert parse_lead_date("not-a-date") is None

    fenced = "Sure, here you go:\n```json\n[{\"id\": \"1\"}]\n```\nHope that helps."
    assert extract_json_array(fenced) == '[{"id": "1"}]'


def test_mock_draft_has_no_em_dashes_and_supports_sender(monkeypatch):
    monkeypatch.setenv("SENDER_NAME", "Abhishek")
    for status in ("new", "stale", "cold"):
        lead = _make_lead(status=status)
        body = _mock_draft(lead)
        assert "—" not in body
        assert "Abhishek" in body


def test_drafter_live_json_and_fallback(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    lead = _make_lead(status="stale", days_since_contact=9)

    mock_res = draft_followup(lead)
    assert mock_res["mode"] == "mock"
    assert mock_res["subject"]

    subj, body = _parse_draft_response('```json\n{"subject": "Quick check\\r\\n", "body": "Hi Alex."}\n```', lead)
    assert subj == "Quick check"
    assert body == "Hi Alex."

    fake_resp = SimpleNamespace(
        content=[SimpleNamespace(type="text", text='{"subject": "Checking in", "body": "Hi Alex, still interested?"}')]
    )
    fake_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: fake_resp))
    live_res = draft_followup(lead, client=fake_client)
    assert live_res["mode"] == "live"
    assert live_res["subject"] == "Checking in"
    assert live_res["draft"] == "Hi Alex, still interested?"

    def boom(**_):
        raise RuntimeError("rate limit")

    broken_client = SimpleNamespace(messages=SimpleNamespace(create=boom))
    fb_res = draft_followup(lead, client=broken_client)
    assert fb_res["mode"] == "mock-fallback"
    assert "rate limit" in fb_res["error"]


def test_notifier_validation_and_log():
    lead = _make_lead(status="new", email="not-an-email")
    log_res = LogNotifier().send(lead, "Hello", subject="Hi")
    assert log_res == {"channel": "log", "sent": False, "error": None}

    gmail = MCPGmailNotifier("https://example.invalid/mcp", "tok")
    fail_res = gmail.send(lead, "Hello", subject="Hi\r\nInject")
    assert fail_res["sent"] is False
    assert fail_res["channel"] == "log-fallback"
    assert "Invalid recipient email" in fail_res["error"]


def test_report_safe_embed_json_case_insensitive(tmp_path):
    payload = {"note": "x</SCRIPT><script>alert(1)</script>\u2028\u2029"}
    embedded = safe_embed_json(payload)
    assert "</SCRIPT" not in embedded
    assert "</script" not in embedded
    assert "\\u2028" in embedded
    assert "\\u2029" in embedded

    out = build_dashboard(
        {
            "run_at": "2026-07-02T00:00:00Z",
            "total_leads": 1,
            "counts": {"new": 1, "warm": 0, "stale": 0, "cold": 0},
            "drafted_count": 1,
            "fallback_count": 0,
            "sent_count": 0,
            "send_failed_count": 0,
            "cooldown_skipped_count": 0,
            "dry_run": True,
            "warnings": [],
            "lead_source_mode": "LocalFileLeadSource",
            "notifier_mode": "LogNotifier",
            "leads": [
                {
                    "id": "<img src=x>",
                    "name": "Test",
                    "email": "t@example.com",
                    "company": "Co",
                    "source": "Web",
                    "interest": "Test",
                    "notes": "x</SCRIPT>",
                    "last_contacted": None,
                    "days_since_contact": None,
                    "status": "new",
                    "action": "drafted",
                    "subject": "Hi",
                    "draft": "Hello",
                    "draft_mode": "mock",
                    "draft_error": None,
                    "sent": False,
                    "sent_channel": "log",
                    "send_error": None,
                }
            ],
        },
        str(tmp_path / "index.html"),
    )
    html = Path(out).read_text(encoding="utf-8")
    assert "escapeHtml(entry.id)" in html
    assert "</SCRIPT>" not in html


def test_run_agent_sample_data_and_warnings(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("MCP_SHEETS_SERVER_URL", "https://example.invalid")
    monkeypatch.delenv("MCP_SHEETS_TOKEN", raising=False)
    monkeypatch.delenv("LEADS_SPREADSHEET", raising=False)
    monkeypatch.setenv("ENABLE_LIVE_SEND", "yes")

    summary = run_agent(
        str(ROOT / "data" / "leads.json"),
        str(tmp_path / "run_log.json"),
        today="2026-07-02",
        dry_run=True,
    )
    assert summary["total_leads"] == 10
    assert summary["counts"] == {"new": 2, "warm": 2, "stale": 3, "cold": 3}
    assert summary["drafted_count"] == 8
    assert summary["dry_run"] is True
    assert any("Google Sheets MCP is partially configured" in w for w in summary["warnings"])
    assert any("ENABLE_LIVE_SEND" in w for w in summary["warnings"])
    assert json.loads((tmp_path / "run_log.json").read_text(encoding="utf-8"))["total_leads"] == 10


def test_run_agent_cooldown_dedup(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    leads_file = tmp_path / "leads.json"
    leads_file.write_text(
        json.dumps([
            {
                "id": "L1",
                "name": "Sam Lee",
                "email": "sam@example.com",
                "company": "Lee LLC",
                "source": "Web",
                "interest": "CRM bot",
                "last_contacted": None,
                "notes": "",
            }
        ]),
        encoding="utf-8",
    )
    sent_log = tmp_path / "sent.json"
    sent_log.write_text(
        json.dumps({"sam@example.com": datetime.now(timezone.utc).isoformat()}),
        encoding="utf-8",
    )
    summary = run_agent(
        str(leads_file),
        sent_log_path=str(sent_log),
        cooldown_days=7,
    )
    assert summary["cooldown_skipped_count"] == 1
    assert summary["drafted_count"] == 0
    assert summary["leads"][0]["action"] == "cooldown-skipped"


def test_local_file_lead_source_loads_sample():
    leads = LocalFileLeadSource(str(ROOT / "data" / "leads.json")).get_leads()
    assert len(leads) == 10
    assert leads[0].id == "L001"


def _load_api_module():
    spec = importlib.util.spec_from_file_location("run_agent_api", str(ROOT / "api" / "run-agent.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_api_auth_and_cors(monkeypatch):
    api = _load_api_module()
    monkeypatch.setenv("RUN_AGENT_SECRET", "s3cr3t")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com")

    assert api._is_authorized(None) is False
    assert api._is_authorized("Bearer wrong") is False
    assert api._is_authorized("Bearer s3cr3t") is True

    assert api._allowed_origin("https://evil.example.com") is None
    assert api._allowed_origin("https://app.example.com") == "https://app.example.com"


@pytest.mark.parametrize("bad_secret", [None, ""])
def test_api_blocks_unauthenticated_live_send(monkeypatch, bad_secret):
    api = _load_api_module()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ENABLE_LIVE_SEND", "true")
    monkeypatch.setenv("MCP_GMAIL_SERVER_URL", "https://example.invalid")
    monkeypatch.setenv("MCP_GMAIL_TOKEN", "tok")
    if bad_secret is None:
        monkeypatch.delenv("RUN_AGENT_SECRET", raising=False)
    else:
        monkeypatch.setenv("RUN_AGENT_SECRET", bad_secret)

    captured = {}

    class DummyHandler(api.handler):
        def __init__(self):
            self.headers = {"Content-Length": "0"}
            self.rfile = io.BytesIO(b"")
            self.wfile = io.BytesIO()

        def send_response(self, status):
            captured["status"] = status

        def send_header(self, k, v):
            captured.setdefault("headers", {})[k] = v

        def end_headers(self):
            pass

    h = DummyHandler()
    h.do_POST()
    assert captured["status"] == 200
    payload = json.loads(h.wfile.getvalue().decode("utf-8"))
    assert payload["dry_run"] is True
    assert any("RUN_AGENT_SECRET" in w for w in payload["warnings"])
