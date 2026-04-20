#!/usr/bin/env python3
"""
🤖 AI Lead Generation Agent — Entry Point

Usage:
    python main.py                          # Single run with config defaults
    python main.py --city "Mumbai"          # Override city
    python main.py --problem "new problem"  # Override problem statement
    python main.py --schedule              # Run daily at configured time
    python main.py --csv-only              # Skip Google Sheets, output CSV only

Environment:
    Requires .env file with API keys (see .env.example)
"""

import argparse
import sys
import os

from dotenv import load_dotenv
from rich.console import Console

console = Console()


def main():
    parser = argparse.ArgumentParser(
        description="🤖 AI Lead Generation Agent for Restaurant SaaS",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                              Run once with config defaults
  python main.py --city "Mumbai"              Target Mumbai
  python main.py --city "Bangalore" --csv-only  Output CSV (no Sheets)
  python main.py --schedule                   Run daily at configured time
        """,
    )
    parser.add_argument(
        "--city", type=str, help="Override target city from config"
    )
    parser.add_argument(
        "--problem", type=str, help="Override problem statement from config"
    )
    parser.add_argument(
        "--config", type=str, default="config.yaml", help="Path to config file"
    )
    parser.add_argument(
        "--schedule", action="store_true", help="Run on a daily schedule"
    )
    parser.add_argument(
        "--csv-only", action="store_true", help="Only output CSV, skip Google Sheets"
    )

    args = parser.parse_args()

    # Load environment variables
    load_dotenv()

    # Validate SerpAPI key only if using serpapi engine
    import yaml as _yaml
    _cfg_path = args.config if hasattr(args, 'config') else "config.yaml"
    try:
        with open(_cfg_path) as _f:
            _cfg = _yaml.safe_load(_f)
        _engine = _cfg.get("scraper", {}).get("engine", "serpapi")
    except Exception:
        _engine = "serpapi"

    if _engine == "serpapi":
        serpapi_keys = os.getenv("SERPAPI_KEYS", "")
        if not serpapi_keys or serpapi_keys == "key1_here,key2_here,key3_here":
            console.print("[red]❌ No SerpAPI keys found in .env file![/red]")
            console.print("   Copy .env.example to .env and add your keys.")
            sys.exit(1)

    # Validate at least one LLM key is present
    gemini_keys = os.getenv("GEMINI_API_KEYS", "")
    github_token = os.getenv("GITHUB_TOKEN", "")
    gemini_placeholder = gemini_keys == "key1_here,key2_here,key3_here"

    if (not gemini_keys or gemini_placeholder) and not github_token:
        console.print("[red]❌ No LLM keys found in .env file![/red]")
        console.print("   Add GEMINI_API_KEYS or GITHUB_TOKEN to your .env")
        sys.exit(1)

    # Initialize key manager
    from utils.key_manager import key_manager
    key_manager.load_keys()

    if args.schedule:
        _run_scheduled(args)
    else:
        _run_once(args)


def _run_once(args):
    """Execute a single run of the agent."""
    from agent.orchestrator import Orchestrator

    console.print("[bold magenta]🚀 Starting AI Lead Generation Agent...[/bold magenta]\n")

    orchestrator = Orchestrator(config_path=args.config)

    # If csv-only mode, disable sheets
    if args.csv_only:
        orchestrator.sheets_writer = None

    leads = orchestrator.run(
        city_override=args.city,
        problem_override=args.problem,
    )

    if leads:
        console.print(f"\n[bold green]✅ Done! Found {len(leads)} qualified leads.[/bold green]")
    else:
        console.print("\n[yellow]⚠ No qualified leads found this run.[/yellow]")


def _run_scheduled(args):
    """Run the agent on a daily schedule."""
    import yaml
    import schedule
    import time

    # Load schedule config
    with open(args.config) as f:
        config = yaml.safe_load(f)

    run_time = config.get("schedule", {}).get("run_time", "08:00")

    console.print(
        f"[bold magenta]⏰ Scheduled mode — will run daily at {run_time}[/bold magenta]"
    )
    console.print("[dim]Press Ctrl+C to stop[/dim]\n")

    def job():
        console.print(f"\n[bold]🔄 Scheduled run starting...[/bold]")
        try:
            _run_once(args)
        except Exception as e:
            console.print(f"[red]Run failed: {e}[/red]")

    # Run immediately on first start
    job()

    # Then schedule daily
    schedule.every().day.at(run_time).do(job)

    try:
        while True:
            schedule.run_pending()
            time.sleep(60)
    except KeyboardInterrupt:
        console.print("\n[yellow]Scheduler stopped by user.[/yellow]")


if __name__ == "__main__":
    main()
