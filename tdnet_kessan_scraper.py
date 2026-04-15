#!/usr/bin/env python3
"""
TDNET 決算短信 Scraper
=====================
Downloads 決算短信 (earnings reports) PDFs via the Yanoshin TDNET API
and Kabutan PDF CDN, which provide access to historical filings
beyond the ~30-day window of TDNET's daily listing pages.

Usage:
    python tdnet_kessan_scraper.py                    # Recent filings for all Nikkei 225
    python tdnet_kessan_scraper.py --code 9984        # SoftBank Group only
    python tdnet_kessan_scraper.py --code 9984 --all-types  # All 決算短信 types
    python tdnet_kessan_scraper.py --code 9984 --hanki      # 半期 only (default)
    python tdnet_kessan_scraper.py --list-only               # Don't download, just list

Data sources:
    - Yanoshin API (https://webapi.yanoshin.jp/tdnet/) for document discovery
    - Kabutan PDF CDN for PDF downloads (archives TDNET PDFs permanently)

Requirements:
    pip install requests
"""

import requests
import os
import re
import time
import argparse
import csv
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, asdict


# ============================================================================
# Configuration
# ============================================================================

YANOSHIN_API_URL = "https://webapi.yanoshin.jp/webapi/tdnet/list/{condition}.json"
KABUTAN_PDF_CDN = "https://tdnet-pdf.kabutan.jp/{date}/{doc_id}.pdf"

# Request settings
REQUEST_TIMEOUT = 30
DELAY_BETWEEN_REQUESTS = 1.0
DELAY_BETWEEN_PDF_DOWNLOADS = 2.0

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

# Default output directory
DEFAULT_OUTPUT_DIR = "."


# ============================================================================
# Nikkei 225 Components (as of 2025) - Code : Company Name
# ============================================================================

NIKKEI_225 = {
    "1332": "ニッスイ",
    "1605": "INPEX",
    "1721": "コムシスHD",
    "1801": "大成建設",
    "1802": "大林組",
    "1803": "清水建設",
    "1808": "長谷工コーポ",
    "1812": "鹿島建設",
    "1925": "大和ハウス工業",
    "1928": "積水ハウス",
    "1963": "日揮HD",
    "2002": "日清製粉グループ本社",
    "2269": "明治HD",
    "2282": "日本ハム",
    "2413": "エムスリー",
    "2432": "ディー・エヌ・エー",
    "2501": "サッポロHD",
    "2502": "アサヒグループHD",
    "2503": "キリンHD",
    "2531": "宝HD",
    "2768": "双日",
    "2801": "キッコーマン",
    "2802": "味の素",
    "2871": "ニチレイ",
    "2914": "日本たばこ産業",
    "3086": "J.フロント リテイリング",
    "3092": "ZOZO",
    "3099": "三越伊勢丹HD",
    "3105": "日清紡HD",
    "3382": "セブン&アイ・HD",
    "3401": "帝人",
    "3402": "東レ",
    "3405": "クラレ",
    "3407": "旭化成",
    "3436": "SUMCO",
    "3659": "ネクソン",
    "3861": "王子HD",
    "3863": "日本製紙",
    "4004": "レゾナック・HD",
    "4005": "住友化学",
    "4021": "日産化学",
    "4042": "東ソー",
    "4043": "トクヤマ",
    "4061": "デンカ",
    "4063": "信越化学工業",
    "4151": "協和キリン",
    "4183": "三井化学",
    "4188": "三菱ケミカルグループ",
    "4208": "UBE",
    "4307": "野村総合研究所",
    "4324": "電通グループ",
    "4385": "メルカリ",
    "4452": "花王",
    "4502": "武田薬品工業",
    "4503": "アステラス製薬",
    "4506": "住友ファーマ",
    "4507": "塩野義製薬",
    "4519": "中外製薬",
    "4523": "エーザイ",
    "4528": "小野薬品工業",
    "4530": "久光製薬",
    "4543": "テルモ",
    "4568": "第一三共",
    "4578": "大塚HD",
    "4612": "日本ペイントHD",
    "4631": "DIC",
    "4689": "Zホールディングス",
    "4704": "トレンドマイクロ",
    "4751": "サイバーエージェント",
    "4755": "楽天グループ",
    "4901": "富士フイルムHD",
    "4902": "コニカミノルタ",
    "4911": "資生堂",
    "5019": "出光興産",
    "5020": "ENEOSホールディングス",
    "5101": "横浜ゴム",
    "5108": "ブリヂストン",
    "5201": "AGC",
    "5202": "日本板硝子",
    "5214": "日本電気硝子",
    "5232": "住友大阪セメント",
    "5233": "太平洋セメント",
    "5301": "東海カーボン",
    "5332": "TOTO",
    "5333": "日本ガイシ",
    "5401": "日本製鉄",
    "5406": "神戸製鋼所",
    "5411": "JFEホールディングス",
    "5413": "日新製鋼",
    "5541": "大平洋金属",
    "5631": "日本製鋼所",
    "5703": "日本軽金属HD",
    "5706": "三井金属鉱業",
    "5707": "東邦亜鉛",
    "5711": "三菱マテリアル",
    "5713": "住友金属鉱山",
    "5714": "DOWA HD",
    "5801": "古河電気工業",
    "5802": "住友電気工業",
    "5803": "フジクラ",
    "5901": "東洋製罐グループHD",
    "6098": "リクルートHD",
    "6103": "オークマ",
    "6113": "アマダ",
    "6141": "DMG森精機",
    "6146": "ディスコ",
    "6178": "日本郵政",
    "6273": "SMC",
    "6301": "小松製作所",
    "6302": "住友重機械工業",
    "6305": "日立建機",
    "6326": "クボタ",
    "6361": "荏原製作所",
    "6367": "ダイキン工業",
    "6370": "栗田工業",
    "6471": "日本精工",
    "6472": "NTN",
    "6473": "ジェイテクト",
    "6479": "ミネベアミツミ",
    "6501": "日立製作所",
    "6503": "三菱電機",
    "6504": "富士電機",
    "6506": "安川電機",
    "6526": "ソシオネクスト",
    "6594": "日本電産",
    "6645": "オムロン",
    "6674": "GSユアサ",
    "6701": "NEC",
    "6702": "富士通",
    "6723": "ルネサスエレクトロニクス",
    "6724": "セイコーエプソン",
    "6752": "パナソニックHD",
    "6753": "シャープ",
    "6758": "ソニーグループ",
    "6762": "TDK",
    "6770": "アルプスアルパイン",
    "6841": "横河電機",
    "6857": "アドバンテスト",
    "6861": "キーエンス",
    "6902": "デンソー",
    "6920": "レーザーテック",
    "6952": "カシオ計算機",
    "6954": "ファナック",
    "6971": "京セラ",
    "6976": "太陽誘電",
    "6981": "村田製作所",
    "6988": "日東電工",
    "7003": "三井E&S",
    "7004": "日立造船",
    "7011": "三菱重工業",
    "7012": "川崎重工業",
    "7013": "IHI",
    "7186": "コンコルディアFG",
    "7201": "日産自動車",
    "7202": "いすゞ自動車",
    "7203": "トヨタ自動車",
    "7205": "日野自動車",
    "7211": "三菱自動車",
    "7261": "マツダ",
    "7267": "本田技研工業",
    "7269": "スズキ",
    "7270": "SUBARU",
    "7272": "ヤマハ発動機",
    "7309": "シマノ",
    "7733": "オリンパス",
    "7735": "SCREENホールディングス",
    "7741": "HOYA",
    "7751": "キヤノン",
    "7752": "リコー",
    "7762": "シチズン時計",
    "7832": "バンダイナムコHD",
    "7911": "凸版印刷",
    "7912": "大日本印刷",
    "7951": "ヤマハ",
    "7974": "任天堂",
    "8001": "伊藤忠商事",
    "8002": "丸紅",
    "8015": "豊田通商",
    "8031": "三井物産",
    "8035": "東京エレクトロン",
    "8053": "住友商事",
    "8058": "三菱商事",
    "8233": "高島屋",
    "8252": "丸井グループ",
    "8253": "クレディセゾン",
    "8267": "イオン",
    "8303": "新生銀行",
    "8304": "あおぞら銀行",
    "8306": "三菱UFJ FG",
    "8308": "りそなHD",
    "8309": "三井住友トラストHD",
    "8316": "三井住友FG",
    "8331": "千葉銀行",
    "8354": "ふくおかFG",
    "8355": "静岡銀行",
    "8411": "みずほFG",
    "8591": "オリックス",
    "8601": "大和証券グループ本社",
    "8604": "野村HD",
    "8628": "松井証券",
    "8630": "SOMPOホールディングス",
    "8697": "日本取引所グループ",
    "8725": "MS&ADインシュアランスグループHD",
    "8750": "第一生命HD",
    "8766": "東京海上HD",
    "8795": "T&Dホールディングス",
    "8801": "三井不動産",
    "8802": "三菱地所",
    "8804": "東京建物",
    "8830": "住友不動産",
    "9005": "東急",
    "9007": "小田急電鉄",
    "9008": "京王電鉄",
    "9009": "京成電鉄",
    "9020": "JR東日本",
    "9021": "JR西日本",
    "9022": "JR東海",
    "9024": "西武HD",
    "9101": "日本郵船",
    "9104": "商船三井",
    "9107": "川崎汽船",
    "9202": "ANAHD",
    "9301": "三菱倉庫",
    "9432": "日本電信電話",
    "9433": "KDDI",
    "9434": "ソフトバンク",
    "9501": "東京電力HD",
    "9502": "中部電力",
    "9503": "関西電力",
    "9531": "東京ガス",
    "9532": "大阪ガス",
    "9602": "東宝",
    "9613": "NTTデータグループ",
    "9735": "セコム",
    "9766": "コナミグループ",
    "9983": "ファーストリテイリング",
    "9984": "ソフトバンクグループ",
}


# ============================================================================
# Data Classes
# ============================================================================

@dataclass
class Disclosure:
    """Represents a single TDNET disclosure entry."""
    date: str           # Filing date (YYYY-MM-DD)
    time: str           # Filing time (HH:MM)
    code: str           # Company code (証券コード, 4 digits)
    company: str        # Company name
    title: str          # Document title
    doc_id: str         # TDNET document ID (e.g., 140120251110594227)
    pdf_url: str        # Kabutan PDF CDN URL
    tdnet_url: str      # Original TDNET URL (may be expired)


# ============================================================================
# Yanoshin API Functions
# ============================================================================

def fetch_company_disclosures(code: str, limit: int = 100) -> list[Disclosure]:
    """
    Fetch disclosures for a company via the Yanoshin TDNET API.

    The Yanoshin API indexes TDNET disclosures with historical coverage
    (years of data, not limited to 30 days like TDNET daily pages).

    Args:
        code: 4-digit company code (e.g., "9984")
        limit: Max results to return (default 100)

    Returns:
        List of Disclosure objects
    """
    url = YANOSHIN_API_URL.format(condition=code)
    params = {"limit": limit}

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        print(f"  Error fetching from Yanoshin API for {code}: {e}")
        return []
    except ValueError as e:
        print(f"  Error parsing JSON from Yanoshin API for {code}: {e}")
        return []

    disclosures = []
    for item in data.get("items", []):
        tdnet = item.get("Tdnet", {})

        pubdate = tdnet.get("pubdate", "")
        # Parse "2025-11-11 15:30:00" -> date and time
        if pubdate:
            parts = pubdate.split(" ")
            date_str = parts[0]
            time_str = parts[1][:5] if len(parts) > 1 else ""
        else:
            continue

        company_code_raw = tdnet.get("company_code", "")
        # Yanoshin returns 5-digit codes (e.g., "99840"), take first 4
        company_code = company_code_raw[:4] if len(company_code_raw) >= 4 else company_code_raw

        title = tdnet.get("title", "")
        company_name = tdnet.get("company_name", "")

        # Extract TDNET document ID from document_url
        # URL format: https://webapi.yanoshin.jp/rd.php?https://www.release.tdnet.info/inbs/{doc_id}.pdf
        doc_url = tdnet.get("document_url", "")
        doc_id = ""
        if doc_url:
            match = re.search(r"/inbs/(\d+)\.pdf", doc_url)
            if match:
                doc_id = match.group(1)

        if not doc_id:
            continue

        # Build Kabutan PDF CDN URL
        # Format: https://tdnet-pdf.kabutan.jp/{YYYYMMDD}/{doc_id}.pdf
        kabutan_date = date_str.replace("-", "")
        pdf_url = KABUTAN_PDF_CDN.format(date=kabutan_date, doc_id=doc_id)

        # Original TDNET URL (may be expired after ~30 days)
        tdnet_url = f"https://www.release.tdnet.info/inbs/{doc_id}.pdf"

        disclosures.append(Disclosure(
            date=date_str,
            time=time_str,
            code=company_code,
            company=company_name,
            title=title,
            doc_id=doc_id,
            pdf_url=pdf_url,
            tdnet_url=tdnet_url,
        ))

    return disclosures


def filter_kessan_tanshin(
    disclosures: list[Disclosure],
    half_year_only: bool = True,
) -> list[Disclosure]:
    """
    Filter disclosures to only 決算短信 documents.

    Args:
        disclosures: List of all disclosures
        half_year_only: If True, only return 半期/中間期 決算短信
    """
    results = []
    for d in disclosures:
        if "決算短信" not in d.title:
            continue

        # Skip corrections/revisions
        if "訂正" in d.title:
            continue

        if half_year_only:
            # "半期" is a substring of "四半期", so we must be careful.
            # Match "中間期" or "第2四半期"/"第２四半期" (the semi-annual quarter).
            # Exclude standalone "四半期" that isn't Q2.
            is_half_year = (
                "中間期" in d.title
                or "第2四半期" in d.title
                or "第２四半期" in d.title
            )
            if not is_half_year:
                continue

        results.append(d)

    return results


# ============================================================================
# IR Disclosure Type Classification
# ============================================================================

DISCLOSURE_TYPES = {
    "kessan_tanshin": {
        "label": "決算短信",
        "patterns": ["決算短信"],
        "exclude": ["訂正"],
        "icon": "📊",
    },
    "forecast_revision": {
        "label": "業績修正",
        "patterns": ["業績予想", "業績修正", "通期業績予想", "業績の修正"],
        "exclude": ["決算短信"],
        "icon": "📈",
    },
    "buyback": {
        "label": "自社株買い",
        "patterns": ["自己株式の取得", "自社株買い", "自己株式取得", "自己株券買付"],
        "exclude": [],
        "icon": "💰",
    },
    "dividend_change": {
        "label": "配当修正",
        "patterns": ["配当予想", "配当の修正", "増配", "減配", "配当方針"],
        "exclude": ["決算短信"],
        "icon": "💵",
    },
    "ma": {
        "label": "M&A",
        "patterns": ["買収", "合併", "事業譲渡", "株式取得", "TOB", "公開買付", "資本業務提携"],
        "exclude": [],
        "icon": "🤝",
    },
    "equity_issuance": {
        "label": "増資・新株発行",
        "patterns": ["新株式発行", "公募増資", "第三者割当", "MSCB", "転換社債"],
        "exclude": [],
        "icon": "📉",
    },
    "stock_split": {
        "label": "株式分割",
        "patterns": ["株式分割", "株式併合"],
        "exclude": [],
        "icon": "✂️",
    },
    "partnership": {
        "label": "業務提携",
        "patterns": ["業務提携", "資本提携", "戦略的提携"],
        "exclude": ["資本業務提携"],  # already in M&A
        "icon": "🤝",
    },
    "ir_event": {
        "label": "IR資料・説明会",
        "patterns": ["決算説明会", "経営方針", "中期経営計画", "投資家向け説明会"],
        "exclude": [],
        "icon": "🎤",
    },
}


def classify_disclosure(title: str) -> str | None:
    """Classify a TDnet disclosure title into one of our types.

    Returns the type key (e.g. 'forecast_revision') or None if unknown.
    Order matters: more specific patterns checked first.
    """
    title_normalized = title.replace("（", "(").replace("）", ")")
    if "訂正" in title:
        return None  # skip corrections

    for type_key, spec in DISCLOSURE_TYPES.items():
        for pattern in spec["patterns"]:
            if pattern in title_normalized:
                # Check exclusions
                if any(ex in title_normalized for ex in spec["exclude"]):
                    continue
                return type_key
    return None


def filter_ir_disclosures(
    disclosures: list[Disclosure],
    types: list[str] = None,
) -> list[tuple[Disclosure, str]]:
    """Filter disclosures to all IR-relevant types, returning (disclosure, type_key) tuples.

    Args:
        disclosures: List of all disclosures
        types: Optional list of type keys to include. If None, all IR types.
    """
    results = []
    allowed = set(types) if types else set(DISCLOSURE_TYPES.keys())
    for d in disclosures:
        type_key = classify_disclosure(d.title)
        if type_key and type_key in allowed:
            results.append((d, type_key))
    return results


def _resolve_kabutan_cdn_url(disclosure: Disclosure) -> Optional[str]:
    """
    Scrape the Kabutan disclosure page to find the actual CDN PDF URL.
    This handles cases where the constructed CDN URL doesn't work.
    """
    kabutan_date = disclosure.date.replace("-", "")
    page_url = f"https://kabutan.jp/disclosures/pdf/{kabutan_date}/{disclosure.doc_id}/"
    try:
        resp = requests.get(page_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 200:
            match = re.search(r'https://tdnet-pdf\.kabutan\.jp/[^"]+\.pdf', resp.text)
            if match:
                return match.group(0)
    except requests.RequestException:
        pass
    return None


def download_pdf(disclosure: Disclosure, output_dir: str) -> Optional[str]:
    """
    Download a PDF from Kabutan's TDNET PDF CDN.

    Strategy:
    1. Try constructed Kabutan CDN URL
    2. Scrape Kabutan disclosure page for actual CDN URL
    3. Fall back to TDNET direct URL

    Returns the saved file path, or None on failure.
    """
    safe_title = re.sub(r'[\\/*?:"<>|]', "", disclosure.title)[:60]
    filename = f"{disclosure.code}_{disclosure.date}_{safe_title}.pdf"
    filepath = os.path.join(output_dir, filename)

    if os.path.exists(filepath):
        print(f"  Already downloaded: {filename}")
        return filepath

    # Build list of URLs to try
    urls_to_try = [
        ("Kabutan CDN", disclosure.pdf_url),
    ]

    def _try_download(source_name: str, url: str) -> bool:
        try:
            resp = requests.get(
                url,
                headers={**HEADERS, "Referer": "https://kabutan.jp/"},
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code == 200 and resp.headers.get("Content-Type", "").startswith("application/pdf"):
                with open(filepath, "wb") as f:
                    f.write(resp.content)
                size_kb = len(resp.content) / 1024
                print(f"  Downloaded ({source_name}): {filename} ({size_kb:.0f} KB)")
                return True
        except requests.RequestException:
            pass
        return False

    # Try constructed CDN URL first
    if _try_download("Kabutan CDN", disclosure.pdf_url):
        return filepath

    # Scrape kabutan page for the actual CDN URL (handles date mismatches)
    resolved_url = _resolve_kabutan_cdn_url(disclosure)
    if resolved_url and resolved_url != disclosure.pdf_url:
        if _try_download("Kabutan CDN (resolved)", resolved_url):
            return filepath

    # Last resort: try TDNET direct (only works for recent ~30 day filings)
    if _try_download("TDNET direct", disclosure.tdnet_url):
        return filepath

    print(f"  Failed to download: {disclosure.title}")
    return None


# ============================================================================
# Main Scraping Logic
# ============================================================================

def scan_kessan(
    company_codes: list[str],
    half_year_only: bool = True,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    download: bool = True,
    limit: int = 100,
) -> list[Disclosure]:
    """
    Scan for 決算短信 filings via Yanoshin API.

    Args:
        company_codes: List of company codes to search
        half_year_only: Only return 半期 reports
        output_dir: Directory to save PDFs
        download: Whether to download PDFs
        limit: Max results per company from API

    Returns:
        List of matching Disclosure objects
    """
    os.makedirs(output_dir, exist_ok=True)

    all_matches = []

    print(f"\n{'='*60}")
    print(f"TDNET 決算短信 Scanner (via Yanoshin API + Kabutan CDN)")
    print(f"{'='*60}")
    print(f"Companies  : {len(company_codes)} codes")
    print(f"Filter     : {'半期決算短信 only' if half_year_only else 'All 決算短信'}")
    print(f"Output     : {os.path.abspath(output_dir)}")
    print(f"{'='*60}\n")

    for code in company_codes:
        name = NIKKEI_225.get(code, "Unknown")
        print(f"Fetching disclosures for {code} ({name})...", end=" ")

        disclosures = fetch_company_disclosures(code, limit=limit)
        if not disclosures:
            print("no data from API")
            continue

        matches = filter_kessan_tanshin(disclosures, half_year_only)
        print(f"found {len(disclosures)} total, {len(matches)} 決算短信 matches")

        for m in matches:
            print(f"    {m.date} [{m.code}] {m.company}: {m.title}")
            all_matches.append(m)

            if download:
                download_pdf(m, output_dir)
                time.sleep(DELAY_BETWEEN_PDF_DOWNLOADS)

        if len(company_codes) > 1:
            time.sleep(DELAY_BETWEEN_REQUESTS)

    # Summary
    print(f"\n{'='*60}")
    print(f"Scan complete!")
    print(f"Total matches: {len(all_matches)}")
    if all_matches:
        print(f"\nMatched filings:")
        for m in all_matches:
            print(f"  {m.date} [{m.code}] {m.company}: {m.title}")
            print(f"         PDF: {m.pdf_url}")
    print(f"{'='*60}\n")

    # Save results to CSV
    if all_matches:
        csv_path = os.path.join(output_dir, "scan_results.csv")
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(asdict(all_matches[0]).keys()))
            writer.writeheader()
            for m in all_matches:
                writer.writerow(asdict(m))
        print(f"Results saved to: {csv_path}")

    return all_matches


# ============================================================================
# CLI
# ============================================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description="TDNET 決算短信 Scraper - Download earnings reports via Yanoshin API + Kabutan CDN",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --code 9984                  # SoftBank Group - 半期決算短信
  %(prog)s --code 9984 --all-types      # SoftBank Group - all 決算短信
  %(prog)s --code 9984 7203 6758        # Multiple companies
  %(prog)s --code 9984 --list-only      # Don't download, just list matches
  %(prog)s --all-nikkei --all-types     # All Nikkei 225, all types

Data sources:
  - Yanoshin API for document discovery (historical, not limited to 30 days)
  - Kabutan PDF CDN for PDF downloads (permanent TDNET PDF archive)
        """
    )

    parser.add_argument("--code", nargs="+", help="Company code(s) to search (e.g., 9984)")
    parser.add_argument("--all-nikkei", action="store_true", help="Search all Nikkei 225 companies")
    parser.add_argument("--all-types", action="store_true", help="Include all 決算短信 types, not just 半期")
    parser.add_argument("--list-only", action="store_true", help="List matches without downloading")
    parser.add_argument("--limit", type=int, default=100, help="Max results per company from API (default: 100)")
    parser.add_argument("--output", default=DEFAULT_OUTPUT_DIR, help="Output directory")

    return parser.parse_args()


def main():
    args = parse_args()

    # Company codes
    if args.code:
        company_codes = args.code
        names = [f"{c} ({NIKKEI_225.get(c, 'Unknown')})" for c in args.code]
        print(f"Target companies: {', '.join(names)}")
    elif args.all_nikkei:
        company_codes = list(NIKKEI_225.keys())
    else:
        print("Error: specify --code or --all-nikkei")
        print("Example: python tdnet_kessan_scraper.py --code 9984")
        return

    # Run scan
    matches = scan_kessan(
        company_codes=company_codes,
        half_year_only=not args.all_types,
        output_dir=args.output,
        download=not args.list_only,
        limit=args.limit,
    )

    if not matches:
        print("\nNo matches found. Tips:")
        print("  - Try --all-types to include Q1/Q3/通期 決算短信")
        print("  - Check the company code is correct (e.g., 9984 for SoftBank Group)")


if __name__ == "__main__":
    main()
