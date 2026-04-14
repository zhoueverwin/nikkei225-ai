"""
Technical indicator calculations from OHLCV data.

Computes: MA(25/75/200), RSI(14), MACD(12,26,9), performance metrics.
Pure Python — no TA library needed.
"""

from pipeline.db import get_connection, get_stock_prices


def calc_sma(closes: list[float], period: int) -> float | None:
    """Simple moving average."""
    if len(closes) < period:
        return None
    return round(sum(closes[-period:]) / period, 2)


def calc_rsi(closes: list[float], period: int = 14) -> float | None:
    """RSI (Relative Strength Index)."""
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains.append(delta)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(delta))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def calc_macd(closes: list[float],
              fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    """MACD line, signal line, histogram."""
    if len(closes) < slow + signal:
        return {"macd": None, "signal": None, "histogram": None}

    def ema(data, period):
        k = 2 / (period + 1)
        result = [data[0]]
        for i in range(1, len(data)):
            result.append(data[i] * k + result[-1] * (1 - k))
        return result

    ema_fast = ema(closes, fast)
    ema_slow = ema(closes, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema(macd_line[slow - 1:], signal)

    return {
        "macd": round(macd_line[-1], 2),
        "signal": round(signal_line[-1], 2) if signal_line else None,
        "histogram": round(macd_line[-1] - signal_line[-1], 2) if signal_line else None,
    }


def calc_performance(closes: list[float], dates: list[str]) -> dict:
    """Calculate return percentages for various periods."""
    if not closes:
        return {}

    current = closes[-1]
    perf = {}

    for label, days in [("1M", 21), ("3M", 63), ("6M", 126), ("1Y", 252)]:
        if len(closes) > days:
            base = closes[-(days + 1)]
            perf[label] = round((current - base) / base * 100, 2)

    return perf


def calc_technicals(company_code: str) -> dict:
    """
    Calculate all technical indicators for a stock.

    Returns dict matching the Pro report technicals schema:
    {latestClose, ma25, ma75, ma200, rsi, macd, performance}
    """
    conn = get_connection()
    prices = get_stock_prices(conn, company_code, days=300)
    conn.close()

    if not prices:
        return {}

    closes = [p["close"] for p in prices if p["close"] is not None]
    dates = [p["date"] for p in prices]

    if not closes:
        return {}

    latest = closes[-1]
    ma25 = calc_sma(closes, 25)
    ma75 = calc_sma(closes, 75)
    ma200 = calc_sma(closes, 200)
    rsi = calc_rsi(closes, 14)
    macd = calc_macd(closes)
    perf = calc_performance(closes, dates)

    return {
        "latestClose": f"{latest:,.0f}円",
        "ma25": f"{ma25:,.0f}円" if ma25 else "N/A",
        "ma75": f"{ma75:,.0f}円" if ma75 else "N/A",
        "ma200": f"{ma200:,.0f}円" if ma200 else "N/A",
        "rsi": str(rsi) if rsi else "N/A",
        "macd": str(macd["macd"]) if macd.get("macd") else "N/A",
        "performance": perf,
        "_raw": {
            "latest": latest,
            "ma25": ma25,
            "ma75": ma75,
            "rsi": rsi,
            "macd_val": macd.get("macd"),
        },
    }
