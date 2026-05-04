"""Chat tool executors — agentic data fetchers scoped to a single {code}.

These are called by the tool-use loop in chat/stream.py. Each executor returns
a dict with three keys:

    summary_for_llm : short human-readable string Claude reads next turn
    widget          : optional {"kind": str, "data": dict} rendered inline in
                      the client; the LLM is told the widget exists so it does
                      not re-describe the tabular data
    citations       : list[{"id": int, "source_type": str, "title": str,
                      "url": str, "pdf_url": str|None, "date": str|None}]

All tools are **pure reads** — they hit the SQLite domain DB plus the already
in-process news fetcher. No mutations, no side effects, no LLM calls.

Design rule (from CLAUDE.md): tools fetch data, LLM analyzes it. We prepare a
terse natural-language summary so the LLM can cite it without re-fetching. The
widget payload is rendered by the UI directly; the LLM never has to describe
tabular data in prose.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from pipeline.db import (
    get_connection,
    get_company,
    get_financial_data,
    get_financial_history,
    get_stock_prices,
)
from pipeline.news import get_company_news


# Anthropic tool-use JSON schema definitions. Names must match the dispatcher
# in chat/stream.py exactly.
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "fetch_news",
        "description": (
            "直近の企業ニュース（Google News + Yahoo Finance JP + 日本経済系RSS）を"
            "取得します。ユーザーが最近の動向、話題、ニュース、記事について質問した"
            "ときに使用してください。結果は最新順で、タイトル・媒体・日付・リンクを含みます。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "何日前まで遡るか（既定 7）。最大 30。",
                    "default": 7,
                    "minimum": 1,
                    "maximum": 30,
                },
                "limit": {
                    "type": "integer",
                    "description": "最大件数（既定 8、最大 15）。",
                    "default": 8,
                    "minimum": 1,
                    "maximum": 15,
                },
            },
        },
    },
    {
        "name": "fetch_disclosures",
        "description": (
            "TDnet 適時開示（業績予想修正、自社株買い、配当変更、M&A など）を取得します。"
            "ユーザーが開示、IR、業績予想、買戻し、配当、資本政策について質問したときに"
            "使用してください。決算短信本体はここには含まれず fetch_edinet_filing を使います。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "types": {
                    "type": "array",
                    "description": (
                        "絞り込むタイプ。未指定なら全タイプ。"
                        " 'forecast_revision' | 'buyback' | 'dividend_change' | 'ma'"
                        " | 'equity_issuance' | 'stock_split' | 'partnership' | 'ir_event'"
                    ),
                    "items": {"type": "string"},
                },
                "days": {
                    "type": "integer",
                    "description": "何日前まで遡るか（既定 90）。",
                    "default": 90,
                    "minimum": 7,
                    "maximum": 730,
                },
                "limit": {
                    "type": "integer",
                    "description": "最大件数（既定 10、最大 30）。",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 30,
                },
            },
        },
    },
    {
        "name": "fetch_peer_comparison",
        "description": (
            "同セクターのピア比較を返します。売上・利益・自己資本比率・EPS など"
            "主要指標を 6〜10 社の横比較で並べます。ユーザーが '他社と比べて'、"
            "'同業' などを問いかけたときに使用。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "description": (
                        "比較する指標キー。'revenue' | 'net_income' | 'operating_profit'"
                        " | 'equity_ratio' | 'eps'。既定 'revenue'。"
                    ),
                    "default": "revenue",
                },
                "limit": {
                    "type": "integer",
                    "description": "対象企業数（既定 8、最大 15）。",
                    "default": 8,
                    "minimum": 3,
                    "maximum": 15,
                },
            },
        },
    },
    {
        "name": "fetch_earnings_calendar",
        "description": (
            "この銘柄および同セクター銘柄の決算発表予定を返します。"
            "ユーザーが '次の決算'、'発表日'、'決算スケジュール' を尋ねたときに使用。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["self", "sector"],
                    "description": "'self' = この銘柄のみ、'sector' = 同セクターも含む。",
                    "default": "self",
                },
                "days_ahead": {
                    "type": "integer",
                    "default": 60,
                    "minimum": 7,
                    "maximum": 180,
                },
            },
        },
    },
    {
        "name": "fetch_stock_price_history",
        "description": (
            "株価の時系列 OHLCV を取得します。ユーザーが株価推移・テクニカル・値動き・"
            "高値安値について質問したときに使用。結果は日足。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "enum": ["1m", "3m", "6m", "1y", "5y"],
                    "default": "3m",
                },
            },
        },
    },
    {
        "name": "fetch_financial_history",
        "description": (
            "過去複数期の財務データ（売上・営業益・純利益・EPS・配当（DPS）・自己資本比率）を"
            "返します。ユーザーが YoY 推移、長期トレンド、配当履歴などを尋ねたときに使用。"
            " metrics 引数で必要な指標のみに絞り込むと、回答が焦点を保ちます。"
            "例：配当質問には metrics=['dps']、EPS推移には metrics=['eps']、"
            "業績全般には metrics 省略（全指標を返す）。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "periods": {
                    "type": "integer",
                    "description": "過去何期分を返すか（既定 8、最大 16）。",
                    "default": 8,
                    "minimum": 2,
                    "maximum": 16,
                },
                "metrics": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [
                            "revenue", "operating_profit", "net_income",
                            "eps", "dps", "equity_ratio",
                        ],
                    },
                    "description": (
                        "返却・表示する指標のサブセット。ユーザーの質問に関係する指標のみを"
                        "指定してください。例: 配当の質問なら ['dps']、収益性なら "
                        "['revenue','operating_profit','net_income']。省略時は全指標。"
                    ),
                },
            },
        },
    },
    {
        "name": "fetch_edinet_filing",
        "description": (
            "有価証券報告書のセクション本文を返します。ユーザーがリスク情報・事業内容・"
            "経営者視点（MD&A）について深く問うたときに使用。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "enum": ["risks", "mgmt_discussion", "business"],
                    "description": "抽出対象のセクション。",
                },
            },
            "required": ["section"],
        },
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mult_to_oku(value: float | int | None) -> str:
    """Format a 百万円-denominated number as X億円 for LLM prose."""
    if value is None:
        return "—"
    try:
        oku = float(value) / 100.0  # 百万 / 100 = 億
    except (TypeError, ValueError):
        return "—"
    if abs(oku) >= 10000:
        return f"{oku / 10000:,.1f}兆円"
    return f"{oku:,.0f}億円"


def _pl_extract(fd_data: dict, key: str) -> dict:
    """Pull a PL metric block {current, prior, yoy_pct} from financial_data JSON."""
    return (fd_data.get("pl") or {}).get(key) or {}


def _cite(cid: int, **kw) -> dict:
    return {"id": cid, **kw}


# ---------------------------------------------------------------------------
# Tool executors
# ---------------------------------------------------------------------------

def fetch_news(code: str, company_name: str, *, days: int = 7, limit: int = 8,
               cid_start: int = 1) -> dict:
    """Latest news, deduped and rate-limited upstream (30min cache in news.py)."""
    items = get_company_news(code, company_name, limit=limit * 2)
    cutoff = datetime.utcnow() - timedelta(days=max(1, min(days, 30)))

    def _parse(d: str | None) -> datetime | None:
        if not d:
            return None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(d[:19], fmt)
            except ValueError:
                continue
        return None

    filtered: list[dict] = []
    for it in items:
        pub = _parse(it.get("publishedAt"))
        if pub is None or pub >= cutoff:
            filtered.append(it)
        if len(filtered) >= limit:
            break

    citations: list[dict] = []
    rows: list[dict] = []
    for idx, it in enumerate(filtered):
        cid = cid_start + idx
        citations.append(_cite(
            cid,
            source_type=it.get("sourceType", "news"),
            title=it.get("title", ""),
            url=it.get("link", ""),
            pdf_url=None,
            date=it.get("publishedAt"),
        ))
        rows.append({
            "id": cid,
            "title": it.get("title", ""),
            "source": it.get("source", ""),
            "date": (it.get("publishedAt") or "")[:10],
            "url": it.get("link", ""),
            "snippet": it.get("snippet", ""),
        })

    if not rows:
        summary = f"{company_name}（{code}）の直近{days}日のニュースは見つかりませんでした。"
    else:
        lines = [f"【{company_name}（{code}）直近{days}日のニュース {len(rows)}件】"]
        for r in rows:
            lines.append(f"[{r['id']}] {r['date']} {r['source']} — {r['title']}")
        summary = "\n".join(lines)

    return {
        "summary_for_llm": summary,
        "widget": {"kind": "news_list", "data": {"rows": rows}} if rows else None,
        "citations": citations,
    }


def fetch_disclosures(code: str, company_name: str, *, types: list[str] | None = None,
                      days: int = 90, limit: int = 10, cid_start: int = 1) -> dict:
    types = types or None
    default_types = (
        "forecast_revision", "buyback", "dividend_change", "ma",
        "equity_issuance", "stock_split", "partnership", "ir_event",
    )
    use_types = types if types else default_types
    placeholders = ",".join("?" * len(use_types))

    cutoff = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")

    conn = get_connection()
    try:
        rows = conn.execute(
            f"""SELECT id, doc_type, title, filing_date, pdf_url
                FROM documents
                WHERE company_id = ?
                  AND doc_type IN ({placeholders})
                  AND filing_date >= ?
                ORDER BY filing_date DESC
                LIMIT ?""",
            (code, *use_types, cutoff, limit),
        ).fetchall()
    finally:
        conn.close()

    citations: list[dict] = []
    out_rows: list[dict] = []
    for idx, r in enumerate(rows):
        cid = cid_start + idx
        citations.append(_cite(
            cid,
            source_type="tdnet",
            title=r["title"] or "",
            url=r["pdf_url"] or "",
            pdf_url=r["pdf_url"] or None,
            date=r["filing_date"],
        ))
        out_rows.append({
            "id": cid,
            "doc_id": r["id"],
            "type": r["doc_type"],
            "title": r["title"],
            "date": r["filing_date"],
            "pdf_url": r["pdf_url"],
        })

    if not out_rows:
        summary = f"{company_name}（{code}）の直近{days}日の該当開示はありません。"
    else:
        lines = [f"【{company_name}（{code}）適時開示 {len(out_rows)}件】"]
        for r in out_rows:
            lines.append(f"[{r['id']}] {r['date']} ({r['type']}) {r['title']}")
        summary = "\n".join(lines)

    return {
        "summary_for_llm": summary,
        "widget": {"kind": "disclosure_list", "data": {"rows": out_rows}} if out_rows else None,
        "citations": citations,
    }


_METRIC_PATH: dict[str, tuple[str, str]] = {
    "revenue": ("pl", "revenue"),
    "net_income": ("pl", "net_income"),
    "operating_profit": ("pl", "operating_profit"),
    "equity_ratio": ("bs", "equity_ratio"),
    "eps": ("per_share", "eps"),
}


def fetch_peer_comparison(code: str, company_name: str, *, metric: str = "revenue",
                          limit: int = 8) -> dict:
    metric = metric if metric in _METRIC_PATH else "revenue"
    group, key = _METRIC_PATH[metric]

    conn = get_connection()
    try:
        self_row = conn.execute(
            "SELECT id, name, sector FROM companies WHERE id = ?", (code,)
        ).fetchone()
        if not self_row or not self_row["sector"]:
            return {
                "summary_for_llm": f"{company_name}（{code}）のセクター情報が取得できず、ピア比較を実行できません。",
                "widget": None,
                "citations": [],
            }
        sector = self_row["sector"]
        peers = conn.execute(
            """SELECT c.id, c.name
               FROM companies c
               WHERE c.sector = ? AND c.is_nikkei225 = 1
               ORDER BY c.id
               LIMIT ?""",
            (sector, max(limit, 3)),
        ).fetchall()

        rows: list[dict] = []
        for p in peers:
            fd = get_financial_data(conn, p["id"])
            if not fd:
                continue
            block = (fd["data"].get(group) or {}).get(key) or {}
            current = block.get("current")
            yoy = block.get("yoy_pct")
            rows.append({
                "code": p["id"],
                "name": p["name"],
                "value": current,
                "yoy_pct": yoy,
                "is_self": p["id"] == code,
            })
    finally:
        conn.close()

    rows.sort(key=lambda r: (r["value"] is None, -(r["value"] or 0)))
    rows = rows[:limit]

    if not rows:
        return {
            "summary_for_llm": f"{sector} セクターのピア財務データが取得できませんでした。",
            "widget": None,
            "citations": [],
        }

    is_monetary = group in ("pl",)
    fmt = _mult_to_oku if is_monetary else (lambda v: f"{v}%" if v is not None else "—")
    lines = [f"【{sector} セクター ピア比較: {metric}】"]
    for r in rows:
        marker = "★" if r["is_self"] else "  "
        val = fmt(r["value"])
        yoy = f"(YoY {r['yoy_pct']:+.1f}%)" if isinstance(r["yoy_pct"], (int, float)) else ""
        lines.append(f"{marker} {r['code']} {r['name']}: {val} {yoy}".rstrip())
    summary = "\n".join(lines)

    return {
        "summary_for_llm": summary,
        "widget": {
            "kind": "peer_table",
            "data": {"metric": metric, "sector": sector, "rows": rows, "is_monetary": is_monetary},
        },
        "citations": [],
    }


def fetch_earnings_calendar(code: str, company_name: str, *, scope: str = "self",
                            days_ahead: int = 60) -> dict:
    now_iso = datetime.utcnow().strftime("%Y-%m-%d")
    cutoff = (datetime.utcnow() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

    conn = get_connection()
    try:
        if scope == "sector":
            self_row = conn.execute(
                "SELECT sector FROM companies WHERE id = ?", (code,)
            ).fetchone()
            sector = self_row["sector"] if self_row else None
            if not sector:
                return {
                    "summary_for_llm": "セクター情報が取得できず、セクター決算予定を返せません。",
                    "widget": None,
                    "citations": [],
                }
            rows = conn.execute(
                """SELECT ec.expected_date, ec.fiscal_year, ec.fiscal_period, ec.confirmed,
                          c.id, c.name
                   FROM earnings_calendar ec
                   JOIN companies c ON ec.company_id = c.id
                   WHERE c.sector = ?
                     AND ec.expected_date >= ? AND ec.expected_date <= ?
                   ORDER BY ec.expected_date ASC
                   LIMIT 30""",
                (sector, now_iso, cutoff),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT ec.expected_date, ec.fiscal_year, ec.fiscal_period, ec.confirmed,
                          c.id, c.name
                   FROM earnings_calendar ec
                   JOIN companies c ON ec.company_id = c.id
                   WHERE c.id = ?
                     AND ec.expected_date >= ?
                   ORDER BY ec.expected_date ASC
                   LIMIT 5""",
                (code, now_iso),
            ).fetchall()
    finally:
        conn.close()

    out_rows = [
        {
            "code": r["id"], "name": r["name"], "date": r["expected_date"],
            "fiscal_year": r["fiscal_year"], "fiscal_period": r["fiscal_period"],
            "confirmed": bool(r["confirmed"]),
        }
        for r in rows
    ]
    if not out_rows:
        summary = f"{company_name}（{code}）の今後の決算予定は登録されていません。"
    else:
        lines = ["【決算予定】"]
        for r in out_rows:
            conf = "確定" if r["confirmed"] else "見込"
            lines.append(
                f"{r['date']} {r['code']} {r['name']} "
                f"{r['fiscal_year'] or ''}{r['fiscal_period'] or ''} ({conf})"
            )
        summary = "\n".join(lines)

    return {
        "summary_for_llm": summary,
        "widget": {"kind": "earnings_schedule", "data": {"rows": out_rows}} if out_rows else None,
        "citations": [],
    }


_PERIOD_DAYS = {"1m": 22, "3m": 66, "6m": 130, "1y": 252, "5y": 1260}


def fetch_stock_price_history(code: str, company_name: str, *, period: str = "3m") -> dict:
    days = _PERIOD_DAYS.get(period, 66)
    conn = get_connection()
    try:
        prices = get_stock_prices(conn, code, days=days)
    finally:
        conn.close()

    if not prices:
        return {
            "summary_for_llm": f"{company_name}（{code}）の株価履歴が取得できませんでした。",
            "widget": None,
            "citations": [],
        }

    first = prices[0]
    last = prices[-1]
    closes = [p["close"] for p in prices if p.get("close") is not None]
    hi = max(closes) if closes else None
    lo = min(closes) if closes else None
    change_pct = ((last["close"] - first["close"]) / first["close"] * 100) if first["close"] else None

    summary = (
        f"【{company_name}（{code}）株価 {period}】\n"
        f"期初 {first['date']} {first['close']:,.0f}円 → 直近 {last['date']} {last['close']:,.0f}円 "
        f"({change_pct:+.1f}%)\n"
        f"高値 {hi:,.0f}円 / 安値 {lo:,.0f}円（終値ベース）"
    )

    return {
        "summary_for_llm": summary,
        "widget": {
            "kind": "sparkline",
            "data": {"period": period, "prices": prices},
        },
        "citations": [],
    }


def fetch_financial_history(code: str, company_name: str, *, periods: int = 8,
                            metrics: list[str] | None = None) -> dict:
    periods = max(2, min(periods, 16))
    allowed = {"revenue", "operating_profit", "net_income", "eps", "dps", "equity_ratio"}
    selected: set[str] = set(m for m in (metrics or []) if m in allowed) or allowed
    conn = get_connection()
    try:
        history = get_financial_history(conn, code, limit=periods)
    finally:
        conn.close()

    if not history:
        return {
            "summary_for_llm": f"{company_name}（{code}）の財務履歴が取得できませんでした。",
            "widget": None,
            "citations": [],
        }

    def _scalar(v):
        """Accept either raw number/string or {current: N} block shape."""
        if v is None:
            return None
        if isinstance(v, dict):
            return v.get("current")
        return v

    # Dividend key discovery — different extraction passes over the years used
    # different names. Check the full set so no row silently shows "—" when
    # the DB actually has a value.
    ANNUAL_KEYS = ("dps_annual", "dps_full_year", "annual_dividend")
    FORECAST_KEYS = (
        "dps_annual_forecast", "dps_forecast_annual",  # both orderings seen
        "dps_forecast_full_year",
    )
    INTERIM_KEYS = ("dps_interim", "dps_q2", "interim_dividend")

    def _first(ps: dict, keys: tuple[str, ...]):
        for k in keys:
            v = _scalar(ps.get(k))
            if v is not None:
                return v
        return None

    rows: list[dict] = []
    for h in history:
        data = h["data"]
        pl = data.get("pl") or {}
        bs = data.get("bs") or {}
        ps = data.get("per_share") or {}
        fc = data.get("forecasts") or {}
        # forecasts.full_year may hold dps under the same key aliases
        fc_fy = fc.get("full_year") if isinstance(fc.get("full_year"), dict) else {}
        rows.append({
            "fiscal_year": h["fiscal_year"],
            "fiscal_period": h["fiscal_period"],
            "revenue": _scalar(pl.get("revenue")),
            "operating_profit": _scalar(pl.get("operating_profit")),
            "net_income": _scalar(pl.get("net_income")),
            "equity_ratio": _scalar(bs.get("equity_ratio")),
            "eps": _scalar(ps.get("eps")),
            "dps_annual": _first(ps, ANNUAL_KEYS),
            "dps_annual_prior": _scalar(ps.get("dps_annual_prior")),
            "dps_annual_forecast": _first(ps, FORECAST_KEYS) or _first(fc_fy, FORECAST_KEYS + ANNUAL_KEYS),
            "dps_interim": _first(ps, INTERIM_KEYS),
        })

    # Back-fill an earlier row's actual annual DPS from a later row's
    # `dps_annual_prior` — e.g. FY2025 row only stored the 100円 forecast, but
    # the Q2-FY2026 filing tells us FY2025 actual was 110円.
    # Rows here are DESC (newest first). Walk in that order so when we see
    # `dps_annual_prior`, we can patch the next (older) row in the list.
    for i in range(len(rows) - 1):
        cur = rows[i]
        nxt = rows[i + 1]  # older period
        prior_from_cur = cur.get("dps_annual_prior")
        if prior_from_cur is not None and nxt.get("dps_annual") is None:
            # Only back-fill if the older row is a Full-Year period
            # (prior refers to the prior full fiscal year, not to Q1/Q2 etc.)
            if "full" in (nxt.get("fiscal_period") or "").lower() or \
               nxt.get("fiscal_period") in ("Full Year", "通期"):
                nxt["dps_annual"] = prior_from_cur
                nxt["dps_source_note"] = "annual_prior_from_next_row"

    # Oldest first for chart consumption.
    rows.reverse()

    lines = [f"【{company_name}（{code}）財務履歴 過去{len(rows)}期】"]
    for r in rows:
        parts: list[str] = []
        if "revenue" in selected:
            parts.append(f"売上 {_mult_to_oku(r['revenue'])}")
        if "operating_profit" in selected:
            parts.append(f"営益 {_mult_to_oku(r['operating_profit'])}")
        if "net_income" in selected:
            parts.append(f"純益 {_mult_to_oku(r['net_income'])}")
        if "eps" in selected:
            parts.append(f"EPS {r['eps'] if r['eps'] is not None else '—'}円")
        if "dps" in selected:
            if r.get("dps_annual") is not None:
                dps_best, dps_tag = r["dps_annual"], "年間"
            elif r.get("dps_annual_forecast") is not None:
                dps_best, dps_tag = r["dps_annual_forecast"], "年間予想"
            elif r.get("dps_interim") is not None:
                dps_best, dps_tag = r["dps_interim"], "中間"
            else:
                dps_best, dps_tag = None, ""
            note = ""
            if r.get("dps_source_note") == "annual_prior_from_next_row":
                note = "※翌期開示の prior 参照"
            dps_s = f"{dps_best}円({dps_tag}){note}" if dps_best is not None else "—"
            parts.append(f"配当 {dps_s}")
        if "equity_ratio" in selected:
            parts.append(
                f"自己資本比率 "
                f"{r['equity_ratio'] if r['equity_ratio'] is not None else '—'}%"
            )
        lines.append(f"{r['fiscal_year']}{r['fiscal_period']}: " + " / ".join(parts))
    summary = "\n".join(lines)

    return {
        "summary_for_llm": summary,
        "widget": {
            "kind": "pl_table",
            "data": {"rows": rows, "metrics": sorted(selected)},
        },
        "citations": [],
    }


_EDINET_SECTION_MAP = {
    "risks": ("事業等のリスク", ["リスク", "risk"]),
    "mgmt_discussion": ("経営者の視点", ["経営者", "MD&A", "mgmt"]),
    "business": ("事業の内容", ["事業の内容", "business"]),
}


def fetch_edinet_filing(code: str, company_name: str, *, section: str,
                        cid_start: int = 1) -> dict:
    label, _ = _EDINET_SECTION_MAP.get(section, (section, []))

    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT id, title, filing_date, pdf_url, text_content
               FROM documents
               WHERE company_id = ? AND doc_type = 'annual_report'
               ORDER BY filing_date DESC
               LIMIT 1""",
            (code,),
        ).fetchone()
    finally:
        conn.close()

    if not row or not row["text_content"]:
        return {
            "summary_for_llm": (
                f"{company_name}（{code}）の有価証券報告書本文が見つかりませんでした。"
                f"（{label}セクションは未取得）"
            ),
            "widget": None,
            "citations": [],
        }

    # Naive but effective: grab a window around the first occurrence of the
    # Japanese section header. Real extraction lives in pipeline/claude_extract.py
    # but that module is async; for inline tool-use we do a best-effort substring.
    text = row["text_content"]
    idx = text.find(label)
    if idx < 0:
        snippet = text[:2000]
    else:
        start = max(0, idx)
        snippet = text[start : start + 3500]

    # Truncate aggressively — Claude will summarize.
    if len(snippet) > 3500:
        snippet = snippet[:3500] + "…"

    citations = [_cite(
        cid_start,
        source_type="edinet",
        title=row["title"] or f"{company_name} 有価証券報告書",
        url=row["pdf_url"] or "",
        pdf_url=row["pdf_url"] or None,
        date=row["filing_date"],
    )]

    summary = (
        f"【{company_name}（{code}）有価証券報告書 {label}（{row['filing_date']}）】\n"
        f"[{cid_start}] 抜粋:\n{snippet}"
    )

    return {
        "summary_for_llm": summary,
        "widget": None,  # the text is already in the summary; no separate widget
        "citations": citations,
    }


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

_DISPATCH = {
    "fetch_news": fetch_news,
    "fetch_disclosures": fetch_disclosures,
    "fetch_peer_comparison": fetch_peer_comparison,
    "fetch_earnings_calendar": fetch_earnings_calendar,
    "fetch_stock_price_history": fetch_stock_price_history,
    "fetch_financial_history": fetch_financial_history,
    "fetch_edinet_filing": fetch_edinet_filing,
}


class UnknownToolError(Exception):
    pass


def execute_tool(name: str, *, code: str, company_name: str,
                 args: dict | None = None, cid_start: int = 1) -> dict:
    """Dispatch a tool call. Raises UnknownToolError for unmapped names.

    The `cid_start` is the next citation id to assign — the caller tracks a
    monotonic counter across tool calls so superscripts stay unique in the
    final answer.
    """
    fn = _DISPATCH.get(name)
    if fn is None:
        raise UnknownToolError(f"Unknown tool: {name}")
    args = args or {}
    kwargs: dict[str, Any] = {"code": code, "company_name": company_name}
    # Tools that number citations accept cid_start.
    if name in ("fetch_news", "fetch_disclosures", "fetch_edinet_filing"):
        kwargs["cid_start"] = cid_start
    kwargs.update(args)
    try:
        return fn(**kwargs)
    except TypeError:
        # Drop unknown args rather than crash the turn.
        safe = {k: v for k, v in kwargs.items() if k in fn.__code__.co_varnames}
        return fn(**safe)
