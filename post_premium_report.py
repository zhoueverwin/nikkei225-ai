"""
CLI tool to post premium reports to the local DB.

Usage examples:

  # Post a company analysis from a markdown file
  python post_premium_report.py --type company --code 9984 \\
    --title "ソフトバンクG: OpenAI評価益の持続性検証" \\
    --price 1980 --file report.md

  # Post an industry research report
  python post_premium_report.py --type industry --sector "電気機器" \\
    --title "半導体製造装置セクター 2026年展望" \\
    --price 2980 --file semiconductor.md

  # Post a macro/theme report
  python post_premium_report.py --type macro \\
    --title "BOJ利上げが日本株セクターに与える影響" \\
    --price 1480 --file boj.md

  # Inline content (for quick posts)
  python post_premium_report.py --type company --code 7203 \\
    --title "トヨタ FY2026展望" --price 1980 \\
    --content "## 概要..."

Auto-extracts summary (first paragraph) and preview (first 200 chars) if not provided.
"""

import argparse
import sys
from pathlib import Path
from uuid import uuid4

from pipeline.db import get_connection


COVER_EMOJI = {
    "company": "📊",
    "industry": "🏭",
    "macro": "🌏",
    "theme": "💡",
}


def main():
    parser = argparse.ArgumentParser(description="Post premium AI analysis report")
    parser.add_argument("--type", choices=["company", "industry", "macro", "theme"], required=True)
    parser.add_argument("--code", help="Company code (for type=company)")
    parser.add_argument("--sector", help="Sector name (for type=industry)")
    parser.add_argument("--title", required=True, help="Report title")
    parser.add_argument("--summary", help="One-line summary (auto-extracted if omitted)")
    parser.add_argument("--preview", help="Preview text (auto-extracted if omitted)")
    parser.add_argument("--content", help="Inline markdown content")
    parser.add_argument("--file", help="Read markdown content from file")
    parser.add_argument("--price", type=int, default=980, help="Price in JPY (default 980)")
    parser.add_argument("--author", default="AI Analyst")
    parser.add_argument("--tags", help="Comma-separated tags")
    parser.add_argument("--emoji", help="Cover emoji (default by type)")
    args = parser.parse_args()

    # Validation
    if args.type == "company" and not args.code:
        sys.exit("ERROR: --code required for type=company")
    if args.type == "industry" and not args.sector:
        sys.exit("ERROR: --sector required for type=industry")

    # Get content
    if args.file:
        content = Path(args.file).read_text(encoding="utf-8")
    elif args.content:
        content = args.content
    else:
        sys.exit("ERROR: --content or --file required")

    # Auto-extract summary (first non-heading paragraph)
    summary = args.summary
    if not summary:
        for line in content.split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and not line.startswith("---"):
                summary = line[:150]
                break

    # Auto-extract preview (first 250 chars of body, no headings)
    preview = args.preview
    if not preview:
        body_text = "\n".join(l for l in content.split("\n") if not l.strip().startswith("#"))
        preview = body_text.strip()[:300]

    # Verify company exists if needed
    conn = get_connection()
    if args.type == "company":
        comp = conn.execute("SELECT name, sector FROM companies WHERE id = ?", (args.code,)).fetchone()
        if not comp:
            conn.close()
            sys.exit(f"ERROR: Company {args.code} not found in DB")

    # Insert
    report_id = str(uuid4())
    conn.execute(
        """INSERT INTO premium_reports
           (id, report_type, company_id, sector, title, summary, preview, content,
            price_jpy, author, tags, cover_emoji)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            report_id, args.type,
            args.code if args.type == "company" else None,
            args.sector if args.type == "industry" else None,
            args.title, summary, preview, content,
            args.price, args.author, args.tags,
            args.emoji or COVER_EMOJI[args.type],
        ),
    )
    conn.commit()
    conn.close()

    print(f"✓ Posted: {args.title}")
    print(f"  ID: {report_id}")
    print(f"  Type: {args.type}")
    print(f"  Price: ¥{args.price:,}")
    print(f"  Length: {len(content)} chars, ~{len(content) // 400} min read")


if __name__ == "__main__":
    main()
