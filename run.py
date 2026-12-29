#!/usr/bin/env python3
"""Run the lead follow-up agent end to end.

Usage:
    python run.py
    python run.py --leads data/leads.json --output-dir output
    python run.py --today 2026-07-02   # pin "today" for reproducible demos
    python run.py --dry-run            # suppress live email sending
"""

import argparse
import os

from lead_followup_bot.agent import run_agent
from lead_followup_bot.config import load_dotenv
from lead_followup_bot.report import build_dashboard


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description="Run the lead follow-up agent.")
    parser.add_argument("--leads", default="data/leads.json", help="Path to leads JSON.")
    parser.add_argument("--output-dir", default="output", help="Where to write run outputs.")
    parser.add_argument(
        "--today",
        default=None,
        help="Pin 'today' as YYYY-MM-DD for reproducible demo runs. Defaults to UTC today.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Force log-only mode even if ENABLE_LIVE_SEND=true.",
    )
    parser.add_argument(
        "--sent-log",
        default=None,
        help="Optional JSON file tracking sent email timestamps for cooldown deduplication.",
    )
    parser.add_argument(
        "--cooldown-days",
        type=int,
        default=None,
        help="Skip emailing leads contacted within this many days (requires --sent-log).",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="Maximum concurrent workers for drafting/sending (default: 4).",
    )
    args = parser.parse_args()

    log_path = os.path.join(args.output_dir, "run_log.json")
    dashboard_path = os.path.join(args.output_dir, "index.html")

    print("Running lead follow-up agent...")
    print(f"  leads source : {args.leads}")
    print(f"  api key set  : {'yes' if os.environ.get('ANTHROPIC_API_KEY') else 'no (using offline templates)'}")
    if args.dry_run:
        print("  dry run      : yes (live sending suppressed)")
    print()

    summary = run_agent(
        args.leads,
        log_path,
        today=args.today,
        dry_run=args.dry_run,
        max_workers=args.max_workers,
        sent_log_path=args.sent_log,
        cooldown_days=args.cooldown_days,
    )
    build_dashboard(summary, dashboard_path)

    print()
    print(
        f"{summary['total_leads']} leads scored — "
        f"{summary['counts']['new']} new, "
        f"{summary['counts']['warm']} warm, "
        f"{summary['counts']['stale']} stale, "
        f"{summary['counts']['cold']} cold"
    )
    print(
        f"{summary['drafted_count']} follow-ups drafted "
        f"({summary['fallback_count']} mock-fallback, "
        f"{summary['sent_count']} sent, "
        f"{summary['send_failed_count']} send-failed, "
        f"{summary['cooldown_skipped_count']} cooldown-skipped)"
    )
    print()
    print(f"Run log   -> {log_path}")
    print(f"Dashboard -> {dashboard_path}  (open this in a browser)")


if __name__ == "__main__":
    main()
