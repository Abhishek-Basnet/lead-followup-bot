# Lead Follow-Up Agent

An autonomous agent that watches a lead list, decides which leads have
gone quiet, and drafts a personalized follow-up for each one â€” without
being asked. Point it at a live CRM and a real email provider and it's
the "Sales Bot" pattern running for real.

By default it reads leads from a local JSON file and only drafts + logs
(nothing is actually sent) â€” a demo that always runs, with zero setup.
Turn on real connectors when you want to show more:

- **Google Sheets**, live, via MCP â€” reads leads from an actual
  spreadsheet instead of `data/leads.json`
- **Gmail**, live, via MCP â€” sends the drafted follow-up for real
  instead of just logging it

See [Live connectors via MCP](#live-connectors-via-mcp). The dashboard's
**Run Agent Now** button calls a live serverless endpoint and re-renders
with a fresh run either way â€” see [Deploy to Vercel](#deploy-to-vercel).

## Quickstart

```bash
cd lead-followup-bot
python run.py
```

That's it â€” no install required. With no `ANTHROPIC_API_KEY` set, drafts
come from an offline template so the demo always works. Then open
`output/index.html` in a browser.

To draft with Claude instead of the offline template:

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python run.py
```

To get the same output every time (useful right before a demo):

```bash
python run.py --today 2026-07-02
```

## What it does

The same pipeline runs from two entrypoints: `run.py` (CLI, and what
Vercel's build step calls) and `api/run-agent.py` (the live endpoint
behind **Run Agent Now**). Both just call `run_agent()` â€” nothing about
the pipeline itself changes based on who's asking.

```
data/leads.json  or  a live Google Sheet (via MCP)
      â”‚
      â–¼
 LeadSource.get_leads()        (1) pull leads â€” local file by default,
      â”‚                            MCP Sheets if configured
      â–¼
 score_leads()                 (2) classify: new / warm / stale / cold
      â”‚
      â–¼
 draft_followup()  per lead    (3) Claude drafts a follow-up (or offline
      â”‚                            template if no API key / call fails)
      â–¼
 Notifier.send()                (4) log the draft by default, or send it
      â”‚                             for real via Gmail (MCP) if enabled
      â–¼
 output/run_log.json  +  output/index.html
```

Scoring rule (tunable in `lead_followup_bot/scorer.py`):

| Status | Meaning                         |
|--------|----------------------------------|
| `new`  | never contacted                  |
| `warm` | contacted in the last 7 days     |
| `stale`| 7â€“13 days since contact          |
| `cold` | 14+ days since contact           |

`new`, `stale`, and `cold` leads get a drafted follow-up. `warm` leads
are left alone on purpose â€” the agent shouldn't nag someone it just
talked to.

## Why it's built this way

- **`LeadSource` / `Notifier` are abstract interfaces**, not hardcoded
  calls. `agent.py` only ever talks to those interfaces, so swapping the
  data source or the send channel never touches the orchestration logic â€”
  same pattern as connecting a new tool to an existing agent.
- **Drafting degrades instead of crashing.** No API key, a network hiccup,
  a rate limit â€” any of those fall back to a template draft with the
  failure reason logged, rather than taking down the whole run. A demo
  bot that dies mid-run because of a flaky API call is worse than one
  that's occasionally generic.
- **The dashboard works both ways.** It loads instantly from a
  build-time snapshot baked into the HTML â€” nothing to host, nothing to
  keep running to view it. The **Run Agent Now** button calls
  `api/run-agent.py`, a Vercel Python function that imports and runs the
  exact same `run_agent()` the CLI uses, so a click triggers a genuine
  fresh run (real Claude drafts, if the API key is set) instead of
  replaying cached data.
- **Reads fail loudly, sends fail quietly.** If the live Sheets source
  is configured and the MCP call fails, `run_agent()` raises â€” silently
  falling back to different (local) data would be more misleading than
  an honest error. If live Gmail sending fails, it falls back to logging
  instead, the same reasoning as the drafter: one bad email tool call
  shouldn't take down the whole run.
- **"A tool was called" and "the tool succeeded" are checked separately.**
  `mcp_client.py` inspects both `mcp_tool_use` blocks (was a tool
  invoked at all) and `mcp_tool_result` blocks (did it report an error).
  An MCP server can return a well-formed response that's an application-level
  failure â€” wrong permissions, invalid recipient â€” and that's invisible
  if you only check that a tool was called.

## Live connectors via MCP

Both connectors are **off by default** â€” the bot runs exactly as before
until you configure them. Each needs an MCP server URL and a token,
which come from wherever you connect Gmail/Sheets to MCP. The easiest
path if you don't want to register your own OAuth app per service is a
hosted connector platform like [Composio](https://composio.dev): connect
Gmail and Google Sheets there once, and it gives you back a per-user MCP
server URL + token for each. Anthropic also maintains a directory of
[remote MCP servers](https://docs.anthropic.com/en/docs/agents-and-tools/remote-mcp-servers)
if you'd rather use a different provider.

Claude's MCP connector reaches out to these servers directly from
Anthropic's cloud, so the URL has to be **publicly reachable** â€” a
`localhost` server won't work even during local testing.

**Google Sheets (reading leads):** set `MCP_SHEETS_SERVER_URL`,
`MCP_SHEETS_TOKEN`, and `LEADS_SPREADSHEET` (the sheet's name or URL â€”
whatever you'd naturally tell someone to find it). All three are
required together, or it falls back to `data/leads.json`. Give the sheet
this header row so the column mapping is unambiguous:

```
id | name | email | company | source | interest | last_contacted | notes
```

**Gmail (sending follow-ups):** set `MCP_GMAIL_SERVER_URL`,
`MCP_GMAIL_TOKEN`, **and** `ENABLE_LIVE_SEND=true`. That third flag is a
deliberate extra step â€” unlike reading a sheet, sending email has a
real, external effect, so it shouldn't turn on just because credentials
happen to be present. **Don't enable this against the sample
`data/leads.json` as-is** â€” those are fictional addresses I made up for
the demo; swap in your own email (or real leads you're allowed to
contact) first.

Both are implemented in `lead_followup_bot/mcp_client.py`, one shared
function that any future MCP-based connector can reuse â€” the pattern
that already worked for `LeadSource`/`Notifier` extends naturally to
this too.

### Non-MCP alternatives

If you'd rather manage your own credentials directly instead of through
an MCP server: `GoogleSheetsLeadSource` in `lead_source.py` sketches a
`gspread`-based version, and `ResendNotifier`/`SendGridNotifier` in
`notifier.py` sketch direct-API email sending. All three currently raise
`NotImplementedError` with the implementation shape commented in â€”
they're a starting point, not wired up.

## Project layout

```
run.py                              CLI entrypoint
vercel.json                         Vercel build config (see Deploy below)
api/run-agent.py                    live endpoint behind "Run Agent Now"
data/leads.json                     sample "CRM" data
lead_followup_bot/
  models.py                         Lead dataclass
  lead_source.py                    LeadSource interface + implementations
  scorer.py                         new / warm / stale / cold classification
  drafter.py                        Claude API call + offline fallback
  notifier.py                       Notifier interface + implementations
  mcp_client.py                     shared MCP-connector call helper
  agent.py                          orchestrates the pipeline
  report.py                         builds the HTML dashboard
  templates/dashboard_template.html the dashboard itself
output/
  run_log.json                      machine-readable run summary
  index.html                        open this in a browser
```

## Deploy to Vercel

Two things happen on deploy:

1. **Build step** â€” `python3 run.py` runs for real on Vercel's build
   machine (Python is included by default) and writes
   `output/index.html`. That's your instant-loading snapshot, current as
   of the last deploy.
2. **Live endpoint** â€” `api/run-agent.py` deploys as its own Vercel
   Python Function. It's the same `run_agent()` pipeline, imported
   directly from `lead_followup_bot/`, just triggered per-request instead
   of at build time. The dashboard's **Run Agent Now** button calls it,
   swaps in the fresh response, and re-renders the ticket list client-side
   â€” no page reload.

Steps:

1. Push this repo to GitHub (see the git instructions above).
2. On [vercel.com](https://vercel.com), **Add New â†’ Project**, import the repo.
3. Framework Preset: it should read `vercel.json` automatically â€” if it
   asks, choose **Other**.
4. Deploy, then open the `.vercel.app` URL and click **Run Agent Now**.

By default the button runs in offline/mock mode â€” same as the CLI, same
reasoning: a demo shouldn't depend on an API key being present.

**To enable live Claude drafting on the button:** in Vercel â†’ Project
Settings â†’ Environment Variables, add `ANTHROPIC_API_KEY`. Nothing else
to change â€” `anthropic` is already in `requirements.txt`, so Vercel
installs it automatically when it builds the function.

**To enable the live Sheets/Gmail connectors:** add their env vars the
same way â€” see [Live connectors via MCP](#live-connectors-via-mcp) for
which ones and what they need to point at.

**Testing the live endpoint locally**, without deploying: install the
[Vercel CLI](https://vercel.com/docs/cli) and run `vercel dev` â€” it
serves both the static dashboard and `api/run-agent.py` together on
`localhost`, exactly as they'll behave once deployed. Opening
`output/index.html` directly as a local file also works for browsing the
snapshot, but the button will report it can't reach the endpoint â€” that
part only exists once something is actually serving `/api/*`.
## Hardening, CLI Options & Tests

- **Automatic `.env` loading** — `run.py` loads `.env` using Python's standard library (no `python-dotenv` required); existing environment variables always take precedence.
- **Safer runs & deduplication** — pass `--dry-run` to suppress live sending, `--sent-log output/sent.json --cooldown-days 7` to skip leads emailed recently, and `--max-workers 4` to control concurrency.
- **Protected HTTP endpoint** — set `RUN_AGENT_SECRET` to require `Authorization: Bearer <secret>` on `POST /api/run-agent`, and `ALLOWED_ORIGINS` for cross-origin allowlisting (same-origin by default). If `ENABLE_LIVE_SEND=true` without `RUN_AGENT_SECRET`, the endpoint automatically runs in dry-run mode.
- **Dashboard UX** — displays each lead's email, generated subject line, Copy Draft / Open in Mail actions, search and sort controls, configuration warnings, and any `mock-fallback` or send errors.
- **Tests & CI** — run locally with `pip install -r requirements-dev.txt && ruff check lead_followup_bot api tests run.py && pytest -v`. GitHub Actions runs lint, tests, and a CLI smoke check on Python 3.11 and 3.12.