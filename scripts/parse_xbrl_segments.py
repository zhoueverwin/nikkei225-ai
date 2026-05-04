#!/usr/bin/env python3
"""Parse segment-level revenue + operating profit out of EDINET XBRL-CSV exports.

EDINET publishes each 有価証券報告書 as a submission folder. Within it, the
``XBRL_TO_CSV`` subdirectory contains a UTF-16 TSV whose filename matches
``jpcrp030000-asr-*.csv``. That file enumerates every XBRL fact as a row of
``(element_id, label, context_id, period, consolidated, duration_or_instant,
unit_id, unit, value)``. Segment-level facts are the ones whose context ID
ends in ``*ReportableSegment*Member`` — one row per segment per element.

We support both accounting standards commonly used by Nikkei 225 issuers:

- **JP-GAAP** (e.g. 良品計画 7453): revenue element ``jpcrp_cor:RevenuesFromExternalCustomers``
  or ``jppfs_cor:OperatingRevenue1``; op-profit element ``jppfs_cor:OperatingIncome``.
- **IFRS**  (e.g. トヨタ 7203): revenue element ``<edinet-prefix>:SalesRevenuesIFRS`` or
  ``OperatingRevenueFromExternalCustomersIFRS``; op-profit ``jpigp_cor:OperatingProfitLossIFRS``.

Aggregate/reconciling contexts (``ReportableSegmentsMember``, ``ReconcilingItemsMember``,
``CorporateExpensesAndElimination*``) are dropped — only the leaf segments are returned.

Usage (library):

    from scripts.parse_xbrl_segments import parse_segments_from_submission
    segments = parse_segments_from_submission(Path("data/edinet/documents/S100X5NI"))
    # -> [{name: "Domestic Business", revenue: 470143000000, op_profit: 52111000000}, ...]

Usage (CLI — debugging a single submission):

    python scripts/parse_xbrl_segments.py data/edinet/documents/S100X5NI
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path
from typing import Iterable

# ---------------------------------------------------------------------------
# Element-ID candidates, in priority order.
#
# We try each in sequence; the first one that yields ≥2 segments wins. This
# keeps the parser robust across taxonomies without requiring per-company
# configuration.
# ---------------------------------------------------------------------------

_REVENUE_SUFFIXES = (
    "SalesRevenuesIFRS",                    # IFRS primary (Toyota)
    "NetSalesIFRS",                         # IFRS alt (SBG)
    "SalesToExternalCustomersIFRS",         # IFRS alt (SBG uses this)
    "OperatingRevenueFromExternalCustomersIFRS",
    "RevenueIFRS",
    "RevenuesFromExternalCustomers",        # JP-GAAP primary (MUJI, most)
    "OperatingRevenue1",                    # JP-GAAP alt
    "OperatingRevenue",
    "NetSalesSummaryOfBusinessResults",
    "NetSales",
)

_OP_PROFIT_SUFFIXES = (
    "SegmentProfitLossIFRS",                # IFRS primary (Hitachi)
    "OperatingProfitLossIFRS",              # IFRS (Toyota)
    "OperatingIncomeLossIFRS",
    "OperatingIncome",                      # JP-GAAP (MUJI)
    "OperatingProfit",
    "SegmentProfitLoss",
    "ProfitLossBeforeTaxIFRS",              # last-resort fallback (SBG — investment co. without OI concept)
)

# Segments that are aggregates/reconciliations, not real business units.
# We drop rows whose context-derived segment name matches these (case-insensitive
# substring match).
_AGGREGATE_MARKERS = (
    "reportablesegmentsmember",             # aggregate of all reportable segments
    "totalofreportablesegments",            # "Total Of Reportable Segments [And Others]" aggregate
    "totalreportable",
    "operatingsegmentsnotincludedinreportable",
    "reconcilingitems",
    "corporateexpensesandelimination",
    "eliminationandcorporate",
    "adjustments",
    "segmentadjustment",
    "consolidatedtotal",
)

_SEGMENT_CTX_RE = re.compile(
    r"^CurrentYearDuration_(.+?)(?:Member)?$"
)


def _clean_segment_name(raw: str) -> str:
    """Convert a raw context segment key to a human-readable name.

    Example: ``jpcrp030000-asr_E03248-000DomesticBusinessReportableSegments``
        → "Domestic Business".
    """
    # Strip the EDINET prefix (e.g. "jpcrp030000-asr_E03248-000")
    name = re.sub(r"^jpcrp\d+[-a-z]*_E\d+-\d+", "", raw)
    # Strip ReportableSegment(s) infix
    name = re.sub(r"ReportableSegments?$", "", name)
    name = re.sub(r"ReportableSegments?", "", name)
    # Convert CamelCase → space-separated words
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    name = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    return name.strip()


def _is_aggregate(raw: str) -> bool:
    low = raw.lower()
    return any(marker in low for marker in _AGGREGATE_MARKERS)


def _safe_int(val: str) -> int | None:
    """Parse a CSV value to int; return None for blanks / dash placeholders."""
    if val is None:
        return None
    v = val.strip()
    if not v or v in ("－", "-", "–", "—", "NaN"):
        return None
    try:
        return int(float(v.replace(",", "")))
    except (ValueError, TypeError):
        return None


def _iter_csv_rows(csv_path: Path) -> Iterable[list[str]]:
    """Yield rows from the UTF-16 TSV, skipping the header."""
    with open(csv_path, encoding="utf-16") as f:
        reader = csv.reader(f, delimiter="\t")
        try:
            next(reader)  # header
        except StopIteration:
            return
        for row in reader:
            if len(row) >= 9:
                yield row


def _find_xbrl_csv(submission_dir: Path) -> Path | None:
    """Locate the jpcrp030000-asr-*.csv inside an EDINET submission folder."""
    candidates = list(submission_dir.glob("XBRL_TO_CSV/jpcrp030000-asr-*.csv"))
    return candidates[0] if candidates else None


def _collect_facts(
    csv_path: Path, element_suffixes: tuple[str, ...],
) -> dict[str, dict[str, int]]:
    """Return {element_id: {segment_name: value}} for the given element suffixes.

    An element matches if its short local-name (after the ``:``) equals any
    suffix in ``element_suffixes``. We scan CurrentYearDuration contexts only
    (most recent annual) and keep only unit JPY numeric facts.
    """
    out: dict[str, dict[str, int]] = {}
    suffix_set = set(element_suffixes)

    for row in _iter_csv_rows(csv_path):
        eid, label, ctx, _period, _consol, _peri, unit_id, _unit, val = row[:9]
        if unit_id != "JPY":
            continue
        if not ctx.startswith("CurrentYearDuration_"):
            continue

        # Element match — compare by local-name suffix (after ":")
        local = eid.split(":")[-1] if ":" in eid else eid
        if local not in suffix_set:
            continue

        # Extract segment key from context
        m = _SEGMENT_CTX_RE.match(ctx)
        if not m:
            continue
        raw_segment = m.group(1)
        if _is_aggregate(raw_segment):
            continue

        v = _safe_int(val)
        if v is None:
            continue

        name = _clean_segment_name(raw_segment)
        if not name:
            continue

        out.setdefault(eid, {})[name] = v
    return out


def _pick_best_element(
    facts: dict[str, dict[str, int]],
    priority: tuple[str, ...],
) -> dict[str, int]:
    """Given facts keyed by element_id, return the segment→value map for the
    highest-priority element that yields ≥2 distinct segments. Empty dict if none.
    """
    suffix_to_eid: dict[str, str] = {}
    for eid in facts:
        local = eid.split(":")[-1] if ":" in eid else eid
        suffix_to_eid[local] = eid

    for suffix in priority:
        eid = suffix_to_eid.get(suffix)
        if eid and len(facts[eid]) >= 2:
            return facts[eid]
    return {}


def parse_segments_from_csv(csv_path: Path) -> list[dict]:
    """Extract segment data from a single EDINET XBRL-CSV.

    Returns:
        ``[{name, revenue, op_profit}, ...]`` sorted by revenue desc. Empty
        list if the CSV has no recognisable segment disclosure.
    """
    revenue_facts = _collect_facts(csv_path, _REVENUE_SUFFIXES)
    profit_facts = _collect_facts(csv_path, _OP_PROFIT_SUFFIXES)

    revenue_map = _pick_best_element(revenue_facts, _REVENUE_SUFFIXES)
    profit_map = _pick_best_element(profit_facts, _OP_PROFIT_SUFFIXES)

    if not revenue_map:
        return []

    # Merge: every segment present in revenue_map gets a row; op_profit may be
    # missing for some segments (that's ok — frontend handles None).
    segments = []
    for name, rev in revenue_map.items():
        segments.append({
            "name": name,
            "revenue": rev,
            "op_profit": profit_map.get(name),
        })

    segments.sort(key=lambda s: -s["revenue"])
    return segments


def parse_segments_from_submission(submission_dir: Path) -> list[dict]:
    """Locate the XBRL CSV inside an EDINET submission folder and parse it.

    Returns an empty list if the folder has no XBRL CSV or no segment data.
    """
    csv_path = _find_xbrl_csv(submission_dir)
    if not csv_path or not csv_path.is_file():
        return []
    try:
        return parse_segments_from_csv(csv_path)
    except Exception as e:
        print(f"  [WARN] parse failed for {csv_path}: {e}", file=sys.stderr)
        return []


def _main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    target = Path(sys.argv[1])
    if target.is_dir():
        segments = parse_segments_from_submission(target)
    elif target.is_file():
        segments = parse_segments_from_csv(target)
    else:
        print(f"Not a file or directory: {target}", file=sys.stderr)
        return 2

    if not segments:
        print("(no segments extracted)")
        return 1

    total_rev = sum(s["revenue"] for s in segments)
    total_op = sum(s["op_profit"] for s in segments if s["op_profit"] is not None)
    print(f"{'Segment':<35} {'Revenue (億円)':>16} {'Op Profit':>14} {'Margin':>8}")
    print("-" * 76)
    for s in segments:
        rev_oku = s["revenue"] / 1e8
        op = s["op_profit"]
        op_str = f"{op/1e8:>14,.0f}" if op is not None else " " * 14
        margin = f"{op/s['revenue']*100:>7.1f}%" if op is not None and s["revenue"] else " " * 8
        print(f"{s['name'][:35]:<35} {rev_oku:>16,.0f} {op_str} {margin:>8}")
    print("-" * 76)
    print(f"{'TOTAL':<35} {total_rev/1e8:>16,.0f} {total_op/1e8:>14,.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
