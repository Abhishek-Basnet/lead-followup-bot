# Lead Follow-Up Agent

An autonomous agent that watches a lead list, scores who has gone quiet, drafts a personalized follow-up (subject + body) for each one, and renders a self-contained **Shift Log** dashboard.

By default it runs in safe offline mode: it reads sample leads from `data/leads.json`, drafts follow-ups with stage-aware templates, and **logs only** (nothing is emailed). When you are ready to go live, plug in:

- **Claude API** (`ANTHROPIC_API_KEY`) — writes tailored follow-up subjects and bodies instead of using offline templates.
- **Google Sheets via MCP** — reads leads from a live spreadsheet instead of `data/leads.json`.
- **Gmail via MCP** — sends drafted follow-ups for real (behind explicit safety gates).

The dashboard's **Run Agent Now** button calls the serverless endpoint at `api/run-agent.py` to trigger a fresh run on demand — see [Deploy to Vercel](#deploy-to-vercel).

## Quickstart

```bash
python run.py
```

No package install is required in offline/mock mode (standard library only). Open `output/index.html` in your browser to inspect the dashboard.

To draft with Claude instead of offline templates:

```bash
pip install -r requirements.txt
cp .env.example .env
# add your ANTHROPIC_API_KEY in .env (run.py loads .env automatically)
python run.py
```

### Common CLI options

```bash
python run.py --today 2026-07-02                                # reproducible demo run
python run.py --dry-run                                         # suppress live Gmail sending
python run.py --sent-log output/sent.json --cooldown-days 7     # avoid re-emailing recent contacts
python run.py --leads path/to/leads.json --output-dir output    # custom input/output paths
python run.py --max-workers 4                                   # concurrent drafting/sending workers
```

## How it works

Both entrypoints — `run.py` (CLI / Vercel build) and `api/run-agent.py` (`POST /api/run-agent`) — execute the same `run_agent()` pipeline:

```text
data/leads.json  or  live Google Sheet (via MCP)
      |
      v
 LeadSource.get_leads()     (1) pull leads (safe date parsing + JSON extraction)
      |
      v
 score_leads()              (2) classify: new / warm / stale / cold (UTC)
      |
      v
 draft_followup()           (3) stage-aware subject + body (Claude or template fallback)
      |
      v
 Notifier.send()            (4) log only (default / --dry-run) or send via Gmail MCP
      |
      v
 output/run_log.json  +  output/index.html
```

### Lead scoring

Thresholds default to `7` and `14` days (override with `STALE_AFTER_DAYS` and `COLD_AFTER_DAYS`):

| Status | Meaning | Action |
|--------|---------|--------|
| `new` | Never contacted | Drafted |
| `warm` | Contacted in the last 6 days (future dates clamped to `0`) | Skipped |
| `stale` | 7–13 days since last contact | Drafted |
| `cold` | 14+ days since last contact | Drafted |

Leads emailed within `--cooldown-days` (when `--sent-log` is configured) are marked `cooldown-skipped` and left alone.

## Security & reliability highlights

- **Protected HTTP endpoint (`api/run-agent.py`)**
  - Set `RUN_AGENT_SECRET` to require `Authorization: Bearer <secret>` on `POST /api/run-agent` (constant-time check).
  - Restricts cross-origin requests via `ALLOWED_ORIGINS` (comma-separated); defaults to same-origin only.
  - Refuses unauthenticated live sends: if `ENABLE_LIVE_SEND=true` without `RUN_AGENT_SECRET`, the endpoint automatically forces `dry_run=True` and appends a warning.
  - Logs full tracebacks server-side and returns generic error JSON on `500` responses.
- **Deduplication & safe builds**
  - `vercel.json` runs `python3 run.py --dry-run` at build time so deploys never accidentally send emails.
  - Optional `--sent-log` + `--cooldown-days` prevents duplicate follow-ups across runs.
- **Prompt-injection & header-injection guards**
  - Untrusted lead fields are wrapped in `<lead_data>` delimiters during drafting and email bodies in `<email_body>` delimiters when calling Gmail MCP.
  - Recipient addresses are validated and email subject lines are stripped of CR/LF/control characters before sending.
- **XSS-safe dashboard rendering**
  - `report.py` escapes `</script` case-insensitively plus `\u2028`/`\u2029` when embedding JSON; `dashboard_template.html` escapes all rendered fields (including `entry.id`) and validates status values.
- **Honest error & warning reporting**
  - `draft_error`, `send_error`, `mock-fallback` drafts, failed sends, and partial MCP env configurations are preserved in `run_log.json` and displayed clearly in the dashboard.
- **Performance**
  - Reuses a single Anthropic client per run and processes leads concurrently with a bounded `ThreadPoolExecutor` (`--max-workers`).

## Live connectors via MCP

Both connectors are **off by default**. To connect without building your own OAuth apps, you can use a hosted MCP provider such as [Composio](https://composio.dev) or another provider from Anthropic's [remote MCP servers](https://docs.anthropic.com/en/docs/agents-and-tools/remote-mcp-servers) directory. Because Claude's MCP connector calls the server from Anthropic's cloud, the server URL must be **publicly reachable** (not `localhost`).

**Google Sheets (reading leads):** set all three of `MCP_SHEETS_SERVER_URL`, `MCP_SHEETS_TOKEN`, and `LEADS_SPREADSHEET`. If only some are set, the agent prints a warning and falls back to `data/leads.json`. Recommended header row:

```text
id | name | email | company | source | interest | last_contacted | notes
```

**Gmail (sending follow-ups):** set `MCP_GMAIL_SERVER_URL`, `MCP_GMAIL_TOKEN`, **and** `ENABLE_LIVE_SEND=true`. Do **not** enable live sending against the fictional addresses in `data/leads.json`.

### Non-MCP alternatives

`GoogleSheetsLeadSource` (`lead_source.py`), `ResendNotifier`, and `SendGridNotifier` (`notifier.py`) provide stubbed interfaces if you prefer direct SDK integrations instead of MCP (direct email APIs also keep the send step out of an LLM prompt).

## Environment variables

See [`.env.example`](.env.example) for the complete template:

| Variable | Default | Purpose |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | *(unset)* | Enables live Claude drafting and MCP connectors |
| `ANTHROPIC_MODEL` | `claude-sonnet-5` | Override the Claude model used for drafting & MCP |
| `SENDER_NAME` | *(unset)* | Optional sender name for draft sign-offs |
| `COMPANY_NAME` | *(unset)* | Optional sender company context for Claude drafts |
| `STALE_AFTER_DAYS` | `7` | Days without contact before a lead is `stale` |
| `COLD_AFTER_DAYS` | `14` | Days without contact before a lead is `cold` |
| `SEND_COOLDOWN_DAYS` | `0` | Default cooldown window used with `--sent-log` |
| `RUN_AGENT_SECRET` | *(unset)* | Bearer token required by `POST /api/run-agent` |
| `ALLOWED_ORIGINS` | *(unset)* | Comma-separated CORS allowlist (blank = same-origin) |
| `MCP_SHEETS_SERVER_URL` | *(unset)* | Remote MCP URL for Google Sheets |
| `MCP_SHEETS_TOKEN` | *(unset)* | Auth token for Google Sheets MCP server |
| `LEADS_SPREADSHEET` | *(unset)* | Sheet name or URL to read |
| `MCP_GMAIL_SERVER_URL` | *(unset)* | Remote MCP URL for Gmail |
| `MCP_GMAIL_TOKEN` | *(unset)* | Auth token for Gmail MCP server |
| `ENABLE_LIVE_SEND` | *(unset)* | Must be `true` to enable live Gmail sending |

## Dashboard features

- Status filter pills (`All`, `New`, `Warm`, `Stale`, `Cold`) with live counts
- Search across name, company, email, source, interest, and notes
- Sort by `Default`, `Oldest Contact`, or `Name (A–Z)`
- Expandable lead tickets showing **email** (`mailto:` link), source, notes, generated **subject**, and draft body
- One-click **Copy Draft** and **Open in Mail** actions on every drafted receipt
- Inline warnings banner, explicit `MOCK FALLBACK` / send-error badges, cooldown-skipped notices, and a dynamic footer matching active modes
- Inline `RUN_AGENT_SECRET` prompt when `POST /api/run-agent` returns `401`

## Project layout

```text
run.py                              CLI entrypoint (loads .env automatically)
vercel.json                         Vercel config (buildCommand runs --dry-run)
pyproject.toml                      pytest & ruff configuration
requirements.txt                    runtime dependency (anthropic for live mode)
requirements-dev.txt                dev dependencies (pytest, ruff)
.env.example                        environment variable template
.github/workflows/ci.yml            GitHub Actions CI (Python 3.11 & 3.12)
api/run-agent.py                    protected POST /api/run-agent endpoint
data/leads.json                     sample lead dataset
lead_followup_bot/
  config.py                         shared config, .env loader, validators, client factory
  models.py                         Lead dataclass
  lead_source.py                    LeadSource interface + Local/Sheets implementations
  scorer.py                         new / warm / stale / cold classification (UTC)
  drafter.py                        stage-aware Claude drafting + template fallback
  notifier.py                       Notifier interface + Log/Gmail MCP implementations
  mcp_client.py                     shared remote MCP connector helper
  agent.py                          pipeline orchestration, concurrency, cooldown dedup
  report.py                         XSS-safe HTML dashboard builder
  templates/dashboard_template.html Shift Log dashboard UI
tests/
  test_bot.py                       unit tests (no external API calls required)
output/
  run_log.json                      machine-readable run summary (generated)
  index.html                        self-contained HTML dashboard (generated)
```

## Deploy to Vercel

1. Import this repository on [vercel.com](https://vercel.com) (**Add New → Project**).
2. Vercel reads `vercel.json` automatically (`buildCommand: python3 run.py --dry-run`, `outputDirectory: output`).
3. Deploy — the dashboard loads from the static build snapshot and **Run Agent Now** calls `api/run-agent.py`.
4. To enable live Claude drafting, set `ANTHROPIC_API_KEY` in **Project Settings → Environment Variables**.
5. Before enabling `ENABLE_LIVE_SEND=true`, also set `RUN_AGENT_SECRET` (and replace `data/leads.json` with a live Google Sheet or your own test email).

To test the live endpoint locally before deploying, install the [Vercel CLI](https://vercel.com/docs/cli) and run `vercel dev`.

## Development & testing

```bash
pip install -r requirements-dev.txt
ruff check lead_followup_bot api tests run.py
pytest -v
python run.py --today 2026-07-02 --dry-run
```

GitHub Actions runs all three checks automatically on Python 3.11 and 3.12 for every push and pull request to `main`.
