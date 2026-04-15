"""
Smart chat response generator — data-driven responses without Claude API.

Generates analyst-quality responses from extracted financial data in the DB.
Used as mock mode when ANTHROPIC_API_KEY is not set, but responses are real
because they're built from actual 決算短信 extraction results.
"""

import json
import re
from pipeline.db import get_connection, get_company, get_financial_data, get_stock_prices
from pipeline.ratios import format_yen, format_change


def _load_context(code: str) -> dict:
    """Load all available data for a company."""
    conn = get_connection()
    company = get_company(conn, code)
    fd_row = get_financial_data(conn, code)
    prices = get_stock_prices(conn, code, days=60)

    # Prefer richest report tier (proplus > pro > free)
    report_row = conn.execute(
        """SELECT report_data FROM reports WHERE company_id = ?
           ORDER BY CASE tier WHEN 'proplus' THEN 0 WHEN 'pro' THEN 1 ELSE 2 END,
                    generated_at DESC
           LIMIT 1""",
        (code,),
    ).fetchone()
    conn.close()

    return {
        "company": company,
        "financials": fd_row["data"] if fd_row else None,
        "prices": prices,
        "report": json.loads(report_row["report_data"]) if report_row and report_row["report_data"] else None,
    }


def _fmt(val, unit=1_000_000) -> str:
    """Format number in Japanese yen style."""
    if val is None:
        return "データなし"
    try:
        return format_yen(float(val), unit)
    except (TypeError, ValueError):
        return str(val)


def _pct(val) -> str:
    if val is None:
        return "N/A"
    try:
        return format_change(float(val))
    except (TypeError, ValueError):
        return str(val)


def _parse_unit(unit_val) -> int:
    """Convert unit string or number to numeric multiplier."""
    if isinstance(unit_val, (int, float)):
        return int(unit_val)
    if isinstance(unit_val, str):
        if "百万" in unit_val:
            return 1_000_000
        if "千" in unit_val:
            return 1_000
        if "億" in unit_val:
            return 100_000_000
    return 1_000_000  # default: 百万円


def _pair_text(label: str, pair: dict, unit: int = 1_000_000) -> str:
    """Format a PeriodPair as readable text."""
    curr = pair.get("current")
    prior = pair.get("prior")
    yoy = pair.get("yoy_pct")
    parts = [f"**{label}**"]
    if curr is not None:
        parts.append(f"当期: {_fmt(curr, unit)}")
    if prior is not None:
        parts.append(f"前年同期: {_fmt(prior, unit)}")
    if yoy is not None:
        parts.append(f"前年同期比: {_pct(yoy)}")
    return " / ".join(parts)


# ---------------------------------------------------------------------------
# Topic matchers — each returns (score, response_func)
# ---------------------------------------------------------------------------

def _match_topic(message: str) -> list[str]:
    """Return list of matched topic keys from the message."""
    topics = []
    msg = message.lower()

    matchers = {
        "overview": ["概要", "全体", "どう", "サマリー", "まとめ", "教えて", "分析"],
        "pl": ["売上", "利益", "損益", "収益", "業績", "P&L", "p&l", "増収", "減益", "増益"],
        "bs": ["資産", "負債", "自己資本", "財政", "バランス", "BS", "b/s"],
        "equity_ratio": ["自己資本比率", "equity"],
        "eps": ["EPS", "eps", "1株", "一株", "株当たり"],
        "risk": ["リスク", "危険", "注意", "懸念", "心配", "問題"],
        "yoy": ["前年", "前期", "比較", "変化", "推移", "YoY", "yoy", "同期"],
        "forecast": ["予想", "見通し", "ガイダンス", "通期", "進捗"],
        "dividend": ["配当", "還元", "dividend"],
        "segment": ["セグメント", "事業", "部門", "segment"],
        "price": ["株価", "チャート", "テクニカル", "MA", "RSI", "MACD"],
        "valuation": ["PER", "PBR", "per", "pbr", "割", "バリュ"],
    }

    for topic, keywords in matchers.items():
        for kw in keywords:
            if kw in message or kw in msg:
                topics.append(topic)
                break

    if not topics:
        topics = ["overview"]

    return topics


# ---------------------------------------------------------------------------
# Response generators — one per topic
# ---------------------------------------------------------------------------

def _gen_overview(ctx: dict) -> str:
    fd = ctx["financials"]
    company = ctx["company"]
    if not fd:
        return f"{company['name']}（{company['id']}）のデータはまだ取得されていません。"

    pl = fd.get("pl", {})
    bs = fd.get("bs", {})
    ps = fd.get("per_share", {})
    unit = _parse_unit(fd.get("unit", 1_000_000))

    name = company["name"]
    fy = fd.get("fiscal_year", "")
    fp = fd.get("fiscal_period", "")

    # Lead with the report summary if available (the smart analysis)
    summary = ""
    if ctx["report"] and ctx["report"].get("summary"):
        summary = ctx["report"]["summary"]

    lines = [f"## {name}（{company['id']}）{fy} {fp}\n"]

    if summary:
        lines.append(f"{summary}\n")

    # Key metrics table
    revenue = pl.get("revenue", {})
    op = pl.get("operating_profit", {})
    pretax = pl.get("pretax_profit", {})
    net_income = pl.get("net_income", {})

    has_data = any(p.get("current") for p in [revenue, op, pretax, net_income])
    if has_data:
        lines.append("| 項目 | 当期 | 前年同期比 |")
        lines.append("|------|------|-----------|")
        for key, label, pair in [
            ("rev", "売上高", revenue),
            ("op", "営業利益", op),
            ("pretax", "税引前利益", pretax),
            ("ni", "最終利益", net_income),
        ]:
            if pair.get("current") is not None:
                curr_str = _fmt(pair["current"], unit)
                yoy_str = _pct(pair.get("yoy_pct")) if pair.get("yoy_pct") is not None else "N/A"
                lines.append(f"| {label} | {curr_str} | {yoy_str} |")

    # Profitability analysis
    if revenue.get("current") and op.get("current"):
        margin = round(float(op["current"]) / float(revenue["current"]) * 100, 1)
        level = "高水準" if margin > 15 else "標準的" if margin > 5 else "低水準"
        lines.append(f"\n営業利益率は **{margin}%** で{level}です。")

    # EPS
    eps = ps.get("eps", {})
    if eps.get("current"):
        eps_line = f"EPS: **{eps['current']}円**"
        if eps.get("prior"):
            eps_change = round((float(eps["current"]) - float(eps["prior"])) / abs(float(eps["prior"])) * 100, 1)
            direction = "増加" if eps_change > 0 else "減少"
            eps_line += f"（前期{eps['prior']}円から{abs(eps_change):.1f}%{direction}）"
        lines.append(eps_line)

    # BS
    eq_ratio = bs.get("equity_ratio", {})
    if eq_ratio.get("current"):
        ratio = float(eq_ratio["current"])
        health = "極めて健全" if ratio > 50 else "健全" if ratio > 30 else "やや注意" if ratio > 15 else "要注意"
        lines.append(f"自己資本比率: **{ratio}%**（{health}）")

    # Price
    if ctx["prices"] and len(ctx["prices"]) >= 2:
        latest = ctx["prices"][-1]
        oldest = ctx["prices"][0]
        price_change = round((latest["close"] - oldest["close"]) / oldest["close"] * 100, 1)
        direction = "上昇" if price_change > 0 else "下落"
        lines.append(f"\n直近株価: **{latest['close']:,.0f}円**（{len(ctx['prices'])}日間で{abs(price_change):.1f}%{direction}）")

    lines.append(f"\n出典: {fy} {fp} 決算短信、株価データ（Yahoo Finance）")
    return "\n".join(lines)


def _gen_pl(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "損益計算書のデータがまだ取得されていません。"

    pl = fd.get("pl", {})
    unit = _parse_unit(fd.get("unit", 1_000_000))

    lines = ["## 損益計算書サマリー\n"]
    lines.append("| 項目 | 前年同期 | 当期 | 増減率 |")
    lines.append("|------|---------|------|--------|")

    for key, label in [
        ("revenue", "売上高/収益"),
        ("operating_profit", "営業利益"),
        ("ordinary_profit", "経常利益"),
        ("pretax_profit", "税引前利益"),
        ("net_income", "最終利益"),
    ]:
        pair = pl.get(key, {})
        if pair.get("current") is not None:
            lines.append(
                f"| {label} | {_fmt(pair.get('prior'), unit)} | "
                f"{_fmt(pair['current'], unit)} | **{_pct(pair.get('yoy_pct'))}** |"
            )

    ps = fd.get("per_share", {}).get("eps", {})
    if ps.get("current"):
        yoy = None
        if ps.get("prior") and ps["prior"] != 0:
            yoy = round((ps["current"] - ps["prior"]) / abs(ps["prior"]) * 100, 1)
        lines.append(f"| EPS | {ps.get('prior', 'N/A')}円 | {ps['current']}円 | **{_pct(yoy)}** |")

    lines.append("\n出典: 決算短信（連結経営成績）")
    return "\n".join(lines)


def _gen_bs(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "財政状態のデータがまだ取得されていません。"

    bs = fd.get("bs", {})
    unit = _parse_unit(fd.get("unit", 1_000_000))

    lines = ["## 財政状態\n"]
    lines.append("| 項目 | 前期末 | 当期末 | 変化 |")
    lines.append("|------|--------|--------|------|")

    for key, label in [
        ("total_assets", "総資産"),
        ("net_assets", "純資産"),
        ("equity", "親会社帰属持分"),
    ]:
        pair = bs.get(key, {})
        if pair.get("current") is not None:
            chg = ""
            if pair.get("prior") and pair["prior"] != 0:
                chg = _pct(round((pair["current"] - pair["prior"]) / abs(pair["prior"]) * 100, 1))
            lines.append(f"| {label} | {_fmt(pair.get('prior'), unit)} | {_fmt(pair['current'], unit)} | {chg} |")

    eq = bs.get("equity_ratio", {})
    if eq.get("current") is not None:
        chg = f"{eq['current'] - eq.get('prior', eq['current']):+.1f}pt" if eq.get("prior") else ""
        lines.append(f"| 自己資本比率 | {eq.get('prior', 'N/A')}% | {eq['current']}% | {chg} |")

    lines.append("\n出典: 決算短信（連結財政状態）")
    return "\n".join(lines)


def _gen_equity_ratio(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "自己資本比率のデータがまだ取得されていません。"

    bs = fd.get("bs", {})
    company = ctx["company"]
    eq = bs.get("equity_ratio", {})
    total_assets = bs.get("total_assets", {})
    equity = bs.get("equity", {})

    if eq.get("current") is None:
        return "自己資本比率のデータが決算短信から取得できませんでした。"

    curr = eq["current"]
    prior = eq.get("prior")
    diff = f"{curr - prior:+.1f}ポイント" if prior else ""
    direction = "改善" if prior and curr > prior else "低下" if prior and curr < prior else "横ばい"

    lines = [
        f"## {company['name']}の自己資本比率分析\n",
        f"**当期末:** {curr}%",
        f"**前期末:** {prior}%" if prior else "",
        f"**変化:** {diff}（{direction}）\n" if diff else "",
    ]

    if total_assets.get("current") and equity.get("current"):
        lines.append(f"総資産 {_fmt(total_assets['current'], fd.get('unit', 1_000_000))} に対し、"
                     f"親会社帰属持分は {_fmt(equity['current'], fd.get('unit', 1_000_000))} です。")

    if curr >= 50:
        lines.append("\n自己資本比率50%超は非常に高い水準です。財務基盤は盤石といえます。")
    elif curr >= 30:
        lines.append(f"\n自己資本比率{curr}%は一般的な水準です。")
    else:
        lines.append(f"\n自己資本比率{curr}%はやや低めの水準です。有利子負債の状況に注意が必要です。")

    lines.append("\n出典: 決算短信（連結財政状態）")
    return "\n".join([l for l in lines if l])


def _gen_risk(ctx: dict) -> str:
    company = ctx["company"]
    fd = ctx["financials"]
    report = ctx["report"]

    lines = [f"## {company['name']}のリスク要因\n"]

    # Use report data if available
    if report and report.get("fivePointAnalysis"):
        for pt in report["fivePointAnalysis"]:
            if "リスク" in pt.get("title", "") or "注意" in pt.get("tag", ""):
                lines.append(f"**{pt['tag']}:** {pt['body']}\n")

    if report and report.get("riskMatrix"):
        for r in report["riskMatrix"]:
            level_ja = {"high": "高", "medium": "中", "low": "低"}.get(r["level"], "")
            lines.append(f"**【{level_ja}リスク】{r['title']}**")
            lines.append(f"{r['desc']}\n")
    elif fd:
        # Generate risks from financial data
        pl = fd.get("pl", {})
        bs = fd.get("bs", {})
        ni = pl.get("net_income", {})

        if ni.get("yoy_pct") and ni["yoy_pct"] < -20:
            lines.append(f"**【業績悪化】** 最終利益が前年同期比{ni['yoy_pct']}%と大幅減益です。減益の要因と持続性の確認が重要です。\n")

        eq = bs.get("equity_ratio", {})
        if eq.get("current") and eq["current"] < 30:
            lines.append(f"**【財務レバレッジ】** 自己資本比率{eq['current']}%はやや低水準です。\n")

        if ni.get("yoy_pct") and ni["yoy_pct"] > 100:
            lines.append("**【一過性要因の可能性】** 利益が前年同期比で2倍以上に急増しています。特殊要因（評価益、資産売却等）の有無を確認する必要があります。\n")

    if len(lines) == 1:
        lines.append("現在の決算データからは重大なリスク要因は検出されていません。ただし、有価証券報告書の「事業等のリスク」セクションの確認を推奨します。")

    lines.append("\n出典: 決算短信、AI分析レポート")
    return "\n".join(lines)


def _gen_yoy(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "前年同期比較のデータがまだ取得されていません。"

    pl = fd.get("pl", {})
    bs = fd.get("bs", {})
    ps = fd.get("per_share", {})
    unit = _parse_unit(fd.get("unit", 1_000_000))

    lines = ["## 前年同期比較\n"]
    lines.append("| 項目 | 前年同期 | 当期 | 変化率 |")
    lines.append("|------|---------|------|--------|")

    for key, label in [
        ("revenue", "売上高/収益"), ("pretax_profit", "税引前利益"),
        ("operating_profit", "営業利益"), ("net_income", "最終利益"),
    ]:
        pair = pl.get(key, {})
        if pair.get("current") and pair.get("prior"):
            lines.append(f"| {label} | {_fmt(pair['prior'], unit)} | {_fmt(pair['current'], unit)} | **{_pct(pair.get('yoy_pct'))}** |")

    eps = ps.get("eps", {})
    if eps.get("current") and eps.get("prior"):
        yoy = round((eps["current"] - eps["prior"]) / abs(eps["prior"]) * 100, 1)
        lines.append(f"| EPS | {eps['prior']}円 | {eps['current']}円 | **{_pct(yoy)}** |")

    for key, label in [("total_assets", "総資産"), ("equity_ratio", "自己資本比率")]:
        pair = bs.get(key, {})
        if pair.get("current") and pair.get("prior"):
            if "比率" in label:
                chg = f"{pair['current'] - pair['prior']:+.1f}pt"
                lines.append(f"| {label} | {pair['prior']}% | {pair['current']}% | **{chg}** |")
            else:
                yoy_val = round((pair["current"] - pair["prior"]) / abs(pair["prior"]) * 100, 1)
                lines.append(f"| {label} | {_fmt(pair['prior'], unit)} | {_fmt(pair['current'], unit)} | **{_pct(yoy_val)}** |")

    # Find biggest change
    changes = []
    for key, label in [("revenue", "売上高"), ("pretax_profit", "税引前利益"), ("net_income", "最終利益")]:
        pair = pl.get(key, {})
        if pair.get("yoy_pct") is not None:
            changes.append((abs(pair["yoy_pct"]), label, pair["yoy_pct"]))
    if changes:
        changes.sort(reverse=True)
        biggest = changes[0]
        lines.append(f"\n最大の変動は**{biggest[1]}**（{_pct(biggest[2])}）です。")

    lines.append("\n出典: 決算短信（連結経営成績・連結財政状態）")
    return "\n".join(lines)


def _gen_forecast(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "業績予想のデータがまだ取得されていません。"

    fc = fd.get("forecasts", {})
    ni = fd.get("pl", {}).get("net_income", {})

    lines = ["## 業績予想・進捗率\n"]

    if fc.get("revenue"):
        lines.append(f"**通期売上高予想:** {_fmt(fc['revenue'], fd.get('unit', 1_000_000))}")
    if fc.get("net_income"):
        lines.append(f"**通期最終利益予想:** {_fmt(fc['net_income'], fd.get('unit', 1_000_000))}")

        if ni.get("current"):
            rate = round(ni["current"] / fc["net_income"] * 100, 1)
            period = fd.get("fiscal_period", "Q2")
            baseline = {"Q1": 25, "Q2": 50, "Q3": 75, "full_year": 100}.get(period, 50)
            deviation = rate - baseline
            status = "順調" if deviation >= 0 else "やや遅れ" if deviation >= -10 else "大幅遅れ"
            lines.append(f"\n**進捗率:** {rate}%（基準: {baseline}%）→ **{status}**")
            if deviation < -10:
                lines.append("⚠ 進捗率が基準を大幅に下回っています。下半期の挽回が必要です。")
    else:
        lines.append("通期業績予想は**非開示**です。")
        lines.append("同社は事業の性質上、通期業績予想を開示していない可能性があります。")

    lines.append("\n出典: 決算短信（業績予想）")
    return "\n".join(lines)


def _gen_dividend(ctx: dict) -> str:
    fd = ctx["financials"]
    if not fd:
        return "配当データがまだ取得されていません。"

    ps = fd.get("per_share", {})
    lines = ["## 配当情報\n"]

    if ps.get("dps_interim") is not None:
        lines.append(f"**中間配当:** {ps['dps_interim']}円/株")
    if ps.get("dps_annual_prior") is not None:
        lines.append(f"**前期年間配当:** {ps['dps_annual_prior']}円/株")
    if ps.get("dps_annual_forecast") is not None:
        lines.append(f"**今期年間配当予想:** {ps['dps_annual_forecast']}円/株")

    if not any(ps.get(k) for k in ["dps_interim", "dps_annual_prior", "dps_annual_forecast"]):
        lines.append("決算短信から配当情報が取得できませんでした。")

    lines.append("\n出典: 決算短信（配当の状況）")
    return "\n".join(lines)


def _gen_segment(ctx: dict) -> str:
    fd = ctx["financials"]
    report = ctx["report"]
    company = ctx["company"]

    lines = [f"## {company['name']}のセグメント分析\n"]

    if report and report.get("segments"):
        for s in report["segments"]:
            lines.append(f"**{s['name']}:** {s.get('result', '')}")
            if s.get("detail"):
                lines.append(f"  {s['detail']}\n")
    elif fd and fd.get("segments"):
        for s in fd["segments"]:
            parts = [f"**{s['name']}**"]
            if s.get("profit") is not None:
                parts.append(f"利益: {_fmt(s['profit'], fd.get('unit', 1_000_000))}")
            if s.get("yoy_pct") is not None:
                parts.append(f"（前年同期比: {_pct(s['yoy_pct'])}）")
            lines.append(" ".join(parts) + "\n")
    else:
        lines.append("セグメント情報は決算短信の本文（3ページ以降）に記載されていますが、現在のデータ抽出では取得していません。")
        lines.append("\n今後の機能追加で、セグメント別の売上・利益の自動抽出を実装予定です。")

    lines.append("\n出典: 決算短信（セグメント情報）、AI分析レポート")
    return "\n".join(lines)


def _gen_price(ctx: dict) -> str:
    prices = ctx["prices"]
    company = ctx["company"]

    if not prices:
        return "株価データがまだ取得されていません。`python -m pipeline sync-prices` を実行してください。"

    latest = prices[-1]
    lines = [f"## {company['name']}の株価情報\n"]
    lines.append(f"**直近終値:** {latest['close']:,.0f}円（{latest['date']}）")
    lines.append(f"**直近高値:** {latest['high']:,.0f}円 / **安値:** {latest['low']:,.0f}円")

    if len(prices) >= 2:
        prev = prices[-2]
        chg = latest["close"] - prev["close"]
        chg_pct = (chg / prev["close"]) * 100
        lines.append(f"**前日比:** {chg:+,.0f}円（{chg_pct:+.2f}%）")

    if len(prices) >= 25:
        ma25 = sum(p["close"] for p in prices[-25:]) / 25
        lines.append(f"\n**25日移動平均:** {ma25:,.0f}円")
        pos = "上" if latest["close"] > ma25 else "下"
        lines.append(f"株価は25日線の{pos}に位置しています。")

    if len(prices) >= 14:
        closes = [p["close"] for p in prices[-15:]]
        gains = [max(0, closes[i] - closes[i-1]) for i in range(1, len(closes))]
        losses = [max(0, closes[i-1] - closes[i]) for i in range(1, len(closes))]
        avg_gain = sum(gains) / 14
        avg_loss = sum(losses) / 14
        if avg_loss > 0:
            rsi = 100 - (100 / (1 + avg_gain / avg_loss))
            lines.append(f"**RSI(14):** {rsi:.1f}")
            if rsi > 70:
                lines.append("RSI 70超は一般的に「買われすぎ」の水準です。")
            elif rsi < 30:
                lines.append("RSI 30未満は一般的に「売られすぎ」の水準です。")

    lines.append("\n出典: 株価データ（Yahoo Finance）")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

TOPIC_GENERATORS = {
    "overview": _gen_overview,
    "pl": _gen_pl,
    "bs": _gen_bs,
    "equity_ratio": _gen_equity_ratio,
    "eps": _gen_pl,  # EPS is part of P&L
    "risk": _gen_risk,
    "yoy": _gen_yoy,
    "forecast": _gen_forecast,
    "dividend": _gen_dividend,
    "segment": _gen_segment,
    "price": _gen_price,
    "valuation": _gen_price,  # basic valuation from price data
}


def generate_smart_response(code: str, message: str) -> str:
    """
    Generate a data-driven response to a user's question about a company.

    Uses actual extracted financial data from the DB — not hardcoded text.
    Covers any question type by matching topics and generating from real numbers.
    """
    ctx = _load_context(code)

    if not ctx["company"]:
        return f"銘柄コード {code} は見つかりませんでした。"

    topics = _match_topic(message)

    # If specific topics matched alongside "overview", drop overview
    specific_topics = [t for t in topics if t != "overview"]
    if specific_topics:
        topics = specific_topics

    # Generate response for each matched topic (max 2 to keep focused)
    parts = []
    seen_generators = set()
    for topic in topics[:2]:
        gen = TOPIC_GENERATORS.get(topic, _gen_overview)
        gen_name = gen.__name__
        if gen_name not in seen_generators:
            seen_generators.add(gen_name)
            parts.append(gen(ctx))

    response = "\n\n".join(parts)

    # Add follow-up suggestions
    response += "\n\n---\n他にご質問があれば、お気軽にどうぞ。セグメント分析、配当情報、株価テクニカルなど幅広くお答えできます。"

    return response
