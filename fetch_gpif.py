"""Fetch GPIF quarterly portfolio data from gpif.go.jp and save to data/gpif_portfolio.json."""
import json, re, unicodedata, urllib.request
from pathlib import Path
from datetime import datetime

URL = "https://www.gpif.go.jp/operation/the-latest-results.html"
OUT = Path(__file__).parent / "data" / "gpif_portfolio.json"
TARGET_PCT = {"国内債券": 25.0, "外国債券": 25.0, "国内株式": 25.0, "外国株式": 25.0}

def wide2narrow(s: str) -> str:
    return unicodedata.normalize("NFKC", s)

def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 N225-AI/1.0"})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
    html_n = wide2narrow(html)

    # As-of date
    date_m = re.search(r"(\d{4})年(\d{1,2})月末", html_n)
    as_of = f"{date_m.group(1)}-{int(date_m.group(2)):02d}" if date_m else "unknown"

    # Quarterly return
    ret_m = re.search(r"[+＋\-−](\d+\.\d+)%（期間収益率）", html_n)
    sign_m = re.search(r"([+\-])(\d+\.\d+)%.*?期間収益率", html_n)
    qtr_return = None
    if sign_m:
        sign = -1 if sign_m.group(1) in ("-", "−") else 1
        qtr_return = sign * float(sign_m.group(2))

    # Total AUM (合計行)
    total_m = re.search(r"<th>合計</th>\s*<td[^>]*>([\d,]+)</td>\s*<td[^>]*>([\d.]+)%", html_n)
    total_aum_bn = round(int(total_m.group(1).replace(",", "")) / 10000, 1) if total_m else None  # 億→兆

    # Asset class rows
    assets = {}
    for name in ["国内債券", "外国債券", "国内株式", "外国株式"]:
        m = re.search(
            rf"<th>{re.escape(name)}</th>\s*<td[^>]*>([\d,]+)</td>\s*<td[^>]*>([\d.]+)%",
            html_n
        )
        if m:
            aum_oku = int(m.group(1).replace(",", ""))
            pct = float(m.group(2))
            target = TARGET_PCT[name]
            assets[name] = {
                "aum_oku": aum_oku,
                "aum_trillion": round(aum_oku / 10000, 1),
                "actual_pct": pct,
                "target_pct": target,
                "deviation_pct": round(pct - target, 2),  # + = over target
            }

    result = {
        "as_of": as_of,
        "fetched_at": datetime.now().strftime("%Y-%m-%d"),
        "total_aum_trillion": total_aum_bn,
        "quarterly_return_pct": qtr_return,
        "assets": assets,
        "source": URL,
    }

    # Load existing to append history
    history = []
    if OUT.exists():
        existing = json.loads(OUT.read_text(encoding="utf-8"))
        history = existing.get("history", [])
        # Replace if same quarter, else append
        history = [h for h in history if h.get("as_of") != as_of]

    history.append(result)
    history.sort(key=lambda x: x["as_of"])

    output = {"latest": result, "history": history[-12:]}  # keep last 12 quarters
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved GPIF data — as_of={as_of}, total={total_aum_bn}兆円, return={qtr_return}%")
    for k, v in assets.items():
        dev = v["deviation_pct"]
        print(f"  {k}: {v['actual_pct']}% (target {v['target_pct']}%, dev {'+' if dev >= 0 else ''}{dev}%)")

if __name__ == "__main__":
    fetch()
