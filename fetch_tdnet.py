"""
TDnet 決算短信取得スクリプト

TDnet（適時開示情報閲覧サービス）から決算短信PDFを取得します。
TDnetは公式APIを提供していないため、RSSフィードとWebスクレイピングで取得します。

注意:
    - TDnetにはAPIがないため、RSSフィードを利用します
    - 過度なアクセスは避けてください（REQUEST_INTERVAL で制御）
    - 利用規約を確認の上、個人利用の範囲でご利用ください

必要パッケージ:
    pip install requests beautifulsoup4 pandas lxml

使い方:
    python fetch_tdnet.py --today                  # 本日の適時開示一覧
    python fetch_tdnet.py --today --nikkei-only     # 日経225銘柄のみ
    python fetch_tdnet.py --download-pdfs           # PDFもダウンロード
"""

import argparse
import re
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

from config import TDNET_DATA_DIR, REQUEST_INTERVAL
from nikkei225_list import get_code_list, get_code_name_dict

# TDnet のURL
TDNET_BASE_URL = "https://www.release.tdnet.info/inbs"
TDNET_RSS_URL = "https://www.release.tdnet.info/inbs/I_list_001_{date}.html"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_tdnet_disclosures(date: str = None) -> pd.DataFrame:
    """
    TDnetから指定日の適時開示一覧を取得

    Parameters:
        date: 日付 (YYYYMMDD形式)。Noneの場合は本日。

    Returns:
        開示情報のDataFrame
    """
    if date is None:
        date = datetime.now().strftime("%Y%m%d")

    # TDnetの一覧ページURL
    url = f"https://www.release.tdnet.info/inbs/I_list_001_{date}.html"

    print(f"  TDnet 開示一覧を取得中: {date}...")
    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        response.encoding = "utf-8"
    except requests.exceptions.HTTPError as e:
        if response.status_code == 404:
            print(f"  {date} の開示情報はありません（休業日の可能性）")
            return pd.DataFrame()
        raise

    soup = BeautifulSoup(response.text, "lxml")

    # テーブルからデータ抽出
    disclosures = []
    table = soup.find("table", class_="tableStyle01")

    if table is None:
        # 代替: 全テーブルを探す
        tables = soup.find_all("table")
        for t in tables:
            rows = t.find_all("tr")
            if len(rows) > 1:
                table = t
                break

    if table is None:
        print("  開示情報テーブルが見つかりませんでした")
        return pd.DataFrame()

    rows = table.find_all("tr")
    for row in rows[1:]:  # ヘッダー行をスキップ
        cols = row.find_all("td")
        if len(cols) >= 4:
            # 時刻
            time_text = cols[0].get_text(strip=True)
            # 証券コード
            code_text = cols[1].get_text(strip=True)
            # 企業名
            company_text = cols[2].get_text(strip=True)
            # 開示タイトル & PDFリンク
            title_cell = cols[3]
            title_text = title_cell.get_text(strip=True)
            pdf_link = ""
            a_tag = title_cell.find("a")
            if a_tag and a_tag.get("href"):
                pdf_link = a_tag["href"]
                if not pdf_link.startswith("http"):
                    pdf_link = f"https://www.release.tdnet.info/inbs/{pdf_link}"

            disclosures.append({
                "time": time_text,
                "code": code_text[:4] if len(code_text) >= 4 else code_text,
                "company": company_text,
                "title": title_text,
                "pdf_url": pdf_link,
                "date": date,
            })

    df = pd.DataFrame(disclosures)
    print(f"  {len(df)} 件の開示情報を取得")
    return df


def filter_nikkei225(df: pd.DataFrame) -> pd.DataFrame:
    """日経225銘柄でフィルタリング"""
    if df.empty:
        return df

    nikkei_codes = set(get_code_list())
    mask = df["code"].isin(nikkei_codes)
    filtered = df[mask].copy()
    print(f"  日経225銘柄: {len(filtered)} 件")
    return filtered


def filter_earnings(df: pd.DataFrame) -> pd.DataFrame:
    """決算短信のみフィルタリング"""
    if df.empty:
        return df

    keywords = ["決算短信", "決算", "業績予想", "配当予想"]
    pattern = "|".join(keywords)
    mask = df["title"].str.contains(pattern, na=False)
    filtered = df[mask].copy()
    print(f"  決算関連: {len(filtered)} 件")
    return filtered


def download_pdf(url: str, save_dir: Path, filename: str = None) -> Path:
    """PDFをダウンロード"""
    if not url:
        return None

    if filename is None:
        filename = url.split("/")[-1]
        if not filename.endswith(".pdf"):
            filename += ".pdf"

    save_path = save_dir / filename
    if save_path.exists():
        print(f"  スキップ（既存）: {filename}")
        return save_path

    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        with open(save_path, "wb") as f:
            f.write(response.content)
        print(f"  ダウンロード完了: {filename}")
        return save_path
    except Exception as e:
        print(f"  ダウンロード失敗: {url} - {e}")
        return None


def main():
    parser = argparse.ArgumentParser(description="TDnet 決算短信取得ツール")
    parser.add_argument("--today", action="store_true", help="本日の開示一覧")
    parser.add_argument("--date", type=str, help="日付指定 (YYYYMMDD)")
    parser.add_argument("--nikkei-only", action="store_true", help="日経225銘柄のみ")
    parser.add_argument("--earnings-only", action="store_true", help="決算短信のみ")
    parser.add_argument("--download-pdfs", action="store_true", help="PDFもダウンロード")
    parser.add_argument("--search", type=str, help="タイトルまたは企業名で検索")

    args = parser.parse_args()

    print("=" * 60)
    print("TDnet 適時開示情報取得")
    print("=" * 60)

    # 日付の決定
    if args.date:
        date = args.date
    else:
        date = datetime.now().strftime("%Y%m%d")

    # データ取得
    df = fetch_tdnet_disclosures(date)

    if df.empty:
        print("\n開示情報がありません")
        return

    # フィルタリング
    if args.nikkei_only:
        df = filter_nikkei225(df)

    if args.earnings_only:
        df = filter_earnings(df)

    if args.search:
        mask = (df["title"].str.contains(args.search, na=False) |
                df["company"].str.contains(args.search, na=False))
        df = df[mask]
        print(f"  検索結果: {len(df)} 件")

    if df.empty:
        print("\n該当する開示情報がありません")
        return

    # 結果表示
    print(f"\n{'='*80}")
    for _, row in df.iterrows():
        print(f"  {row['time']} | {row['code']} {row['company']}")
        print(f"         {row['title']}")
        if row['pdf_url']:
            print(f"         PDF: {row['pdf_url']}")
        print()

    # CSV保存
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    save_path = TDNET_DATA_DIR / f"tdnet_{date}_{timestamp}.csv"
    df.to_csv(save_path, index=False, encoding="utf-8-sig")
    print(f"保存完了: {save_path}")

    # PDFダウンロード
    if args.download_pdfs:
        pdf_dir = TDNET_DATA_DIR / "pdfs" / date
        pdf_dir.mkdir(parents=True, exist_ok=True)
        print(f"\nPDFダウンロード開始 ({len(df)} 件)...")
        for _, row in df.iterrows():
            if row["pdf_url"]:
                safe_name = re.sub(r'[\\/*?:"<>|]', '_', f"{row['code']}_{row['company']}_{row['title']}")
                download_pdf(row["pdf_url"], pdf_dir, f"{safe_name[:80]}.pdf")
                time.sleep(REQUEST_INTERVAL)


if __name__ == "__main__":
    main()
