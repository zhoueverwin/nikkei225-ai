"""
Claude API enrichment for data that can't be extracted by regex.

Used for:
- Segment breakdown (variable format in PDF body, pages 3+)
- Qualitative commentary extraction
- Fallback when regex parser misses fields
"""

import json
from typing import Optional

from anthropic import Anthropic

from config import ANTHROPIC_API_KEY
from pipeline.models import Segment


def _get_client() -> Anthropic:
    if not ANTHROPIC_API_KEY:
        raise ValueError(
            "ANTHROPIC_API_KEY not set. Run: export ANTHROPIC_API_KEY='sk-ant-...'"
        )
    return Anthropic(api_key=ANTHROPIC_API_KEY)


def extract_segments(text: str, company_code: str) -> list[Segment]:
    """
    Extract business segment breakdown from 決算短信 body text using Claude Haiku.

    Sends extracted text (not images) to keep costs at ~$0.002/call.
    """
    client = _get_client()

    prompt = f"""You are extracting business segment data from a Japanese 決算短信 (earnings report).

Company code: {company_code}

Extract ONLY the data explicitly shown in the text. Do NOT estimate or calculate values.
Return a JSON array of segments. Each segment has:
- "name": segment name (Japanese)
- "revenue": revenue in millions of yen (百万円), null if not shown
- "profit": segment profit in millions of yen (百万円), null if not shown
- "prior_revenue": prior period revenue, null if not shown
- "prior_profit": prior period profit, null if not shown

If no segment data is found, return an empty array [].
Return ONLY valid JSON, no explanation.

Text from 決算短信:
{text[:8000]}"""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )

    try:
        content = response.content[0].text.strip()
        # Handle markdown code blocks
        if content.startswith("```"):
            content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        segments_raw = json.loads(content)
        segments = []
        for s in segments_raw:
            seg = Segment(
                name=s.get("name", ""),
                revenue=s.get("revenue"),
                profit=s.get("profit"),
                prior_revenue=s.get("prior_revenue"),
                prior_profit=s.get("prior_profit"),
            )
            # Calculate YoY if both current and prior profit exist
            if seg.profit is not None and seg.prior_profit is not None and seg.prior_profit != 0:
                seg.yoy_pct = round((seg.profit - seg.prior_profit) / abs(seg.prior_profit) * 100, 1)
            segments.append(seg)
        return segments
    except (json.JSONDecodeError, IndexError, KeyError) as e:
        print(f"  Warning: Claude segment extraction failed: {e}")
        return []


def extract_qualitative_summary(text: str, company_name: str) -> Optional[str]:
    """
    Extract a brief qualitative summary from management commentary.
    Used for the "what changed" section of reports.
    """
    client = _get_client()

    prompt = f"""You are analyzing a Japanese 決算短信 for {company_name}.

From the text below, extract the key qualitative points:
1. What were the main drivers of performance change?
2. Were there any one-time items or extraordinary factors?
3. What is the company's outlook commentary?

Respond in Japanese, 3-5 bullet points, factual only. No opinions or recommendations.

Text:
{text[:6000]}"""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1000,
        messages=[{"role": "user", "content": prompt}],
    )

    return response.content[0].text.strip()
