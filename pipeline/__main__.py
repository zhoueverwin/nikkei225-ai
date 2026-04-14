"""
Nikkei225 AI Analyzer — CLI Entry Point

Usage:
    python -m pipeline setup                        # First-time setup
    python -m pipeline fetch --code 9984            # Download 決算短信
    python -m pipeline sync-prices --code 9984      # Sync stock prices
    python -m pipeline extract --code 9984          # Extract financial data from PDF
    python -m pipeline analyze --code 9984 --tier free  # Generate AI report
    python -m pipeline run --code 9984 --tier all   # Full pipeline: fetch+extract+analyze
    python -m pipeline scan                         # Register existing PDFs in DB
"""

import argparse
import sys
from pathlib import Path

# Ensure project root is in path
sys.path.insert(0, str(Path(__file__).parent.parent))


def cmd_setup(args):
    """First-time setup: init DB, seed companies."""
    from pipeline.db import init_db, get_connection, seed_companies

    print("Initializing database...")
    init_db()

    print("Seeding Nikkei 225 companies...")
    conn = get_connection()
    seed_companies(conn)
    conn.close()

    print("\nSetup complete!")
    print("Next steps:")
    print("  1. Set your Claude API key: export ANTHROPIC_API_KEY='sk-ant-...'")
    print("  2. Scan existing PDFs:      python -m pipeline scan")
    print("  3. Generate a report:       python -m pipeline run --code 9984 --tier free")


def cmd_fetch(args):
    """Download 決算短信 PDFs."""
    from pipeline.sync_documents import download_kessan

    codes = args.code if args.code else []
    if args.all_nikkei:
        from nikkei225_list import get_code_list
        codes = get_code_list()

    if not codes:
        print("Error: specify --code or --all-nikkei")
        return

    download_kessan(codes, all_types=args.all_types)


def cmd_scan(args):
    """Scan filesystem for existing PDFs and register in DB."""
    from pipeline.sync_documents import scan_and_register_pdfs
    from config import BASE_DIR

    directory = Path(args.dir) if args.dir else BASE_DIR
    print(f"Scanning for PDFs in {directory}...")
    scan_and_register_pdfs(directory)


def cmd_sync_prices(args):
    """Sync stock prices from yfinance."""
    from pipeline.sync_stock_prices import sync_stock, sync_multiple

    if args.code:
        if len(args.code) == 1:
            sync_stock(args.code[0], days=args.days)
        else:
            sync_multiple(args.code, days=args.days)
    elif args.all_nikkei:
        from nikkei225_list import get_code_list
        sync_multiple(get_code_list(), days=args.days)
    else:
        print("Error: specify --code or --all-nikkei")


def cmd_extract(args):
    """Extract financial data from PDF."""
    from pipeline.extract import extract_financial_data

    for code in args.code:
        print(f"\nExtracting {code}...")
        fd = extract_financial_data(
            code,
            pdf_path=args.pdf,
            use_claude=not args.no_claude,
        )
        if fd:
            print(f"  Revenue:  {fd.pl.revenue.current:,.0f}" if fd.pl.revenue.current else "  Revenue: N/A")
            print(f"  Net Inc:  {fd.pl.net_income.current:,.0f}" if fd.pl.net_income.current else "  Net Inc: N/A")
            print(f"  EPS:      {fd.per_share.eps.current}" if fd.per_share.eps.current else "  EPS: N/A")
            print(f"  Confidence: {fd.confidence:.0%}")


def cmd_analyze(args):
    """Generate AI analysis report."""
    from pipeline.generate_report import generate_report

    for code in args.code:
        tiers = ["free", "pro", "proplus"] if args.tier == "all" else [args.tier]
        for tier in tiers:
            report = generate_report(code, tier=tier, pdf_path=args.pdf)
            if report:
                summary = report.get("summary", "N/A")
                print(f"  Summary: {summary[:120]}...")


def cmd_run(args):
    """Full pipeline: fetch → extract → analyze."""
    from pipeline.extract import extract_financial_data
    from pipeline.generate_report import generate_report
    from pipeline.sync_stock_prices import sync_stock

    for code in args.code:
        print(f"\n{'='*60}")
        print(f"Full pipeline for {code}")
        print(f"{'='*60}")

        # Sync prices
        print("\n[1/3] Syncing stock prices...")
        sync_stock(code, days=90)

        # Extract
        print("\n[2/3] Extracting financial data...")
        fd = extract_financial_data(code, pdf_path=args.pdf, use_claude=not args.no_claude)
        if fd is None:
            print(f"  Failed to extract data for {code}")
            continue

        # Generate reports
        tiers = ["free", "pro", "proplus"] if args.tier == "all" else [args.tier]
        for tier in tiers:
            print(f"\n[3/3] Generating {tier} report...")
            report = generate_report(code, tier=tier, fd=fd)
            if report:
                signal = {"positive": "🟢", "negative": "🔴", "neutral": "🟡"}.get(
                    report.get("signal", ""), "🟡"
                )
                print(f"  {signal} {report.get('summary', '')[:100]}...")


def main():
    parser = argparse.ArgumentParser(
        prog="nikkei225-ai",
        description="Nikkei225 AI Analyzer — ローカル実行型 日本株AI分析ツール",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # setup
    sub = subparsers.add_parser("setup", help="First-time setup")
    sub.set_defaults(func=cmd_setup)

    # fetch
    sub = subparsers.add_parser("fetch", help="Download 決算短信 PDFs")
    sub.add_argument("--code", nargs="+", help="Stock code(s)")
    sub.add_argument("--all-nikkei", action="store_true", help="All Nikkei 225 stocks")
    sub.add_argument("--all-types", action="store_true", help="All 決算短信 types (not just 半期)")
    sub.set_defaults(func=cmd_fetch)

    # scan
    sub = subparsers.add_parser("scan", help="Scan filesystem for existing PDFs")
    sub.add_argument("--dir", help="Directory to scan (default: project root)")
    sub.set_defaults(func=cmd_scan)

    # sync-prices
    sub = subparsers.add_parser("sync-prices", help="Sync stock prices from yfinance")
    sub.add_argument("--code", nargs="+", help="Stock code(s)")
    sub.add_argument("--all-nikkei", action="store_true")
    sub.add_argument("--days", type=int, default=90, help="Days of history (default: 90)")
    sub.set_defaults(func=cmd_sync_prices)

    # extract
    sub = subparsers.add_parser("extract", help="Extract financial data from PDF")
    sub.add_argument("--code", nargs="+", required=True, help="Stock code(s)")
    sub.add_argument("--pdf", help="Direct path to PDF")
    sub.add_argument("--no-claude", action="store_true", help="Skip Claude enrichment")
    sub.set_defaults(func=cmd_extract)

    # analyze
    sub = subparsers.add_parser("analyze", help="Generate AI analysis report")
    sub.add_argument("--code", nargs="+", required=True, help="Stock code(s)")
    sub.add_argument("--tier", default="free", choices=["free", "pro", "proplus", "all"])
    sub.add_argument("--pdf", help="Direct path to PDF")
    sub.set_defaults(func=cmd_analyze)

    # run (full pipeline)
    sub = subparsers.add_parser("run", help="Full pipeline: fetch+extract+analyze")
    sub.add_argument("--code", nargs="+", required=True, help="Stock code(s)")
    sub.add_argument("--tier", default="free", choices=["free", "pro", "proplus", "all"])
    sub.add_argument("--pdf", help="Direct path to PDF")
    sub.add_argument("--no-claude", action="store_true", help="Skip Claude segment extraction")
    sub.set_defaults(func=cmd_run)

    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return

    args.func(args)


if __name__ == "__main__":
    main()
