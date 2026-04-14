"""
EDINET 財務データ取得スクリプト

EDINET API v2を使って有価証券報告書のデータを取得します。

前提条件:
    1. EDINET API キーの取得（無料）
       https://disclosure2dl.edinet-fsa.go.jp/guide/static/register
    2. config.py の EDINET_API_KEY を設定

必要パッケージ:
    pip install requests pandas

使い方:
    python fetch_edinet.py --date 2025-03-31            # 特定日の書類一覧
    python fetch_edinet.py --date-range 2025-03-01 2025-03-31  # 期間指定
    python fetch_edinet.py --download --doc-id S100XXXX  # 書類ダウンロード
    python fetch_edinet.py --search トヨタ               # 企業名で検索
"""

import argparse
import json
import os
import time
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests

from config import EDINET_API_KEY, EDINET_DATA_DIR, REQUEST_INTERVAL
from nikkei225_list import get_code_list, get_code_name_dict

# EDINET API v2 ベースURL
EDINET_API_BASE = "https://api.edinet-fsa.go.jp/api/v2"


def check_api_key():
    """APIキーの確認"""
    if not EDINET_API_KEY:
        print("=" * 60)
        print("エラー: EDINET_API_KEY が設定されていません")
        print()
        print("以下の手順でAPIキーを取得してください:")
        print("1. https://disclosure2dl.edinet-fsa.go.jp/guide/static/register にアクセス")
        print("2. メールアドレスを登録")
        print("3. 届いたメールに記載されたAPIキーを確認")
        print("4. config.py の EDINET_API_KEY に設定、または環境変数を設定:")
        print('   export EDINET_API_KEY="your_api_key_here"')
        print("=" * 60)
        return False
    return True


def get_document_list(date: str, doc_type: str = "2") -> pd.DataFrame:
    """
    指定日の書類一覧を取得

    Parameters:
        date: 日付 (YYYY-MM-DD)
        doc_type: "1"=メタデータのみ, "2"=書類一覧も取得

    Returns:
        書類一覧のDataFrame
    """
    url = f"{EDINET_API_BASE}/documents.json"
    params = {
        "date": date,
        "type": doc_type,
        "Subscription-Key": EDINET_API_KEY,
    }

    print(f"  {date} の書類一覧を取得中...")
    response = requests.get(url, params=params)
    response.raise_for_status()
    data = response.json()

    if data.get("metadata", {}).get("status") != "200":
        print(f"  警告: APIステータス異常 - {data.get('metadata', {})}")
        return pd.DataFrame()

    results = data.get("results", [])
    if not results:
        print(f"  {date} の書類はありません")
        return pd.DataFrame()

    df = pd.DataFrame(results)
    print(f"  {len(df)} 件の書類を取得")
    return df


def filter_nikkei225_documents(df: pd.DataFrame) -> pd.DataFrame:
    """日経225銘柄の書類のみフィルタリング"""
    if df.empty:
        return df

    nikkei_codes = set(get_code_list())

    # EDINETではEDINETコードが使われるため、証券コード(secCode)でフィルタ
    # secCodeは5桁（末尾0付き）の場合がある
    def match_code(sec_code):
        if pd.isna(sec_code):
            return False
        sec_code = str(sec_code).strip()
        # 5桁の場合、先頭4桁を使う
        if len(sec_code) == 5:
            sec_code = sec_code[:4]
        return sec_code in nikkei_codes

    mask = df["secCode"].apply(match_code)
    filtered = df[mask].copy()
    print(f"  日経225銘柄: {len(filtered)} 件")
    return filtered


def filter_by_doc_type(df: pd.DataFrame, doc_type_codes: list = None) -> pd.DataFrame:
    """
    書類種別でフィルタリング

    主な書類種別コード:
        120: 有価証券報告書
        130: 四半期報告書
        140: 半期報告書
        150: 臨時報告書
        160: 有価証券届出書
    """
    if doc_type_codes is None:
        doc_type_codes = ["120"]  # デフォルトは有価証券報告書

    if df.empty:
        return df

    mask = df["docTypeCode"].astype(str).isin([str(c) for c in doc_type_codes])
    filtered = df[mask].copy()
    return filtered


def download_document(doc_id: str, save_dir: Path = None, doc_format: str = "5") -> Path:
    """
    書類をダウンロード

    Parameters:
        doc_id: 書類管理番号
        save_dir: 保存先ディレクトリ
        doc_format: "1"=XBRL, "2"=PDF, "3"=代替書類PDF, "4"=英文XBRL, "5"=CSV

    Returns:
        保存先パス
    """
    if save_dir is None:
        save_dir = EDINET_DATA_DIR / "documents"
        save_dir.mkdir(exist_ok=True)

    url = f"{EDINET_API_BASE}/documents/{doc_id}"
    params = {
        "type": doc_format,
        "Subscription-Key": EDINET_API_KEY,
    }

    print(f"  書類 {doc_id} をダウンロード中 (形式={doc_format})...")
    response = requests.get(url, params=params)
    response.raise_for_status()

    content_type = response.headers.get("Content-Type", "")

    if "application/json" in content_type:
        # エラーレスポンス
        error_data = response.json()
        print(f"  エラー: {error_data}")
        return None

    # ZIPファイルとして保存・展開
    if "application/octet-stream" in content_type or "application/zip" in content_type:
        zip_path = save_dir / f"{doc_id}.zip"
        with open(zip_path, "wb") as f:
            f.write(response.content)

        # ZIP展開
        extract_dir = save_dir / doc_id
        extract_dir.mkdir(exist_ok=True)
        try:
            with zipfile.ZipFile(BytesIO(response.content)) as zf:
                zf.extractall(extract_dir)
            print(f"  展開完了: {extract_dir}")
            # ZIP削除
            zip_path.unlink()
            return extract_dir
        except zipfile.BadZipFile:
            # ZIPでない場合はそのまま保存
            print(f"  保存完了: {zip_path}")
            return zip_path
    else:
        # PDFなどの場合
        ext = "pdf" if "pdf" in content_type else "bin"
        file_path = save_dir / f"{doc_id}.{ext}"
        with open(file_path, "wb") as f:
            f.write(response.content)
        print(f"  保存完了: {file_path}")
        return file_path


def search_documents_by_name(df: pd.DataFrame, keyword: str) -> pd.DataFrame:
    """企業名でフィルタリング"""
    if df.empty:
        return df

    mask = df["filerName"].str.contains(keyword, na=False)
    return df[mask].copy()


def fetch_date_range(start_date: str, end_date: str, nikkei_only: bool = True,
                     edinet_code: str = None, sec_code: str = None,
                     search_keyword: str = None, doc_type_codes: list = None) -> pd.DataFrame:
    """
    指定期間の書類一覧を取得（日付ごとに即フィルタで高速化）

    edinet_code / sec_code / search_keyword を指定すると、
    日付ごとにフィルタして該当分だけ蓄積します（全件取得を回避）。
    """
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")

    all_docs = []
    current = start
    total_fetched = 0

    while current <= end:
        # 土日をスキップ（EDINETは営業日のみ）
        if current.weekday() >= 5:
            current += timedelta(days=1)
            continue

        date_str = current.strftime("%Y-%m-%d")
        df = get_document_list(date_str)

        if not df.empty:
            total_fetched += len(df)

            # 即座にフィルタ
            if nikkei_only:
                df = filter_nikkei225_documents(df)

            if edinet_code:
                df = df[df["edinetCode"].astype(str).str.strip() == edinet_code]

            if sec_code:
                df = df[df["secCode"].astype(str).str.strip().str[:4] == sec_code]

            if search_keyword:
                mask = (
                    df["filerName"].astype(str).str.contains(search_keyword, na=False) |
                    df["secCode"].astype(str).str.contains(search_keyword, na=False) |
                    df["edinetCode"].astype(str).str.contains(search_keyword, na=False)
                )
                df = df[mask]

            if doc_type_codes:
                df = df[df["docTypeCode"].astype(str).isin([str(c) for c in doc_type_codes])]

            if not df.empty:
                all_docs.append(df)
                print(f"    → {len(df)} 件ヒット!")

        current += timedelta(days=1)
        time.sleep(REQUEST_INTERVAL)

    if all_docs:
        result = pd.concat(all_docs, ignore_index=True)
        print(f"\n検索完了: {len(result)} 件ヒット（全{total_fetched}件中）")
        return result
    print(f"\n検索完了: 0 件（全{total_fetched}件中）")
    return pd.DataFrame()


def main():
    parser = argparse.ArgumentParser(description="EDINET 財務データ取得ツール")
    parser.add_argument("--date", type=str, help="書類一覧取得日 (YYYY-MM-DD)")
    parser.add_argument("--date-range", nargs=2, metavar=("START", "END"),
                        help="期間指定 (YYYY-MM-DD YYYY-MM-DD)")
    parser.add_argument("--download", action="store_true", help="書類をダウンロード")
    parser.add_argument("--doc-id", type=str, help="ダウンロードする書類ID")
    parser.add_argument("--doc-format", type=str, default="5",
                        choices=["1", "2", "3", "4", "5"],
                        help="書類形式: 1=XBRL, 2=PDF, 3=代替PDF, 4=英文XBRL, 5=CSV")
    parser.add_argument("--search", type=str, help="企業名で検索")
    parser.add_argument("--code", type=str, help="証券コードで検索（例: 9984）")
    parser.add_argument("--edinet-code", type=str, help="EDINETコードで検索（例: E02778）")
    parser.add_argument("--doc-type", nargs="+", default=["120"],
                        help="書類種別コード: 120=有報, 130=四半期, 140=半期")
    parser.add_argument("--all-companies", action="store_true",
                        help="日経225以外も含めて取得")

    args = parser.parse_args()

    if not check_api_key():
        return

    print("=" * 60)
    print("EDINET 財務データ取得")
    print("=" * 60)

    # 書類ダウンロード
    if args.download and args.doc_id:
        download_document(args.doc_id, doc_format=args.doc_format)
        return

    # 日付指定
    if args.date:
        df = get_document_list(args.date)
        if not args.all_companies:
            df = filter_nikkei225_documents(df)
        df = filter_by_doc_type(df, args.doc_type)
    elif args.date_range:
        df = fetch_date_range(
            args.date_range[0], args.date_range[1],
            nikkei_only=not args.all_companies,
            edinet_code=getattr(args, 'edinet_code', None),
            sec_code=getattr(args, 'code', None),
            search_keyword=getattr(args, 'search', None),
            doc_type_codes=args.doc_type,
        )
    else:
        # デフォルト: 直近の営業日
        today = datetime.now()
        df = get_document_list(today.strftime("%Y-%m-%d"))
        if not args.all_companies:
            df = filter_nikkei225_documents(df)

    # --date-range の場合はフィルタ済みなのでスキップ
    skip_filters = args.date_range is not None

    # 証券コードフィルタ
    if not skip_filters and args.code and not df.empty:
        code = args.code.strip()
        mask = df["secCode"].astype(str).str.strip().str[:4] == code
        df = df[mask]
        print(f"  証券コード '{code}' の検索結果: {len(df)} 件")

    # EDINETコードフィルタ
    if not skip_filters and args.edinet_code and not df.empty:
        ecode = args.edinet_code.strip()
        mask = df["edinetCode"].astype(str).str.strip() == ecode
        df = df[mask]
        print(f"  EDINETコード '{ecode}' の検索結果: {len(df)} 件")

    # 検索フィルタ（企業名 + secCode + edinetCode を横断検索）
    if not skip_filters and args.search and not df.empty:
        keyword = args.search.strip()
        mask = (
            df["filerName"].astype(str).str.contains(keyword, na=False) |
            df["secCode"].astype(str).str.contains(keyword, na=False) |
            df["edinetCode"].astype(str).str.contains(keyword, na=False)
        )
        df = df[mask]
        print(f"  '{keyword}' の検索結果: {len(df)} 件")

    if not df.empty:
        # 結果表示
        display_cols = ["docID", "edinetCode", "secCode", "filerName", "docDescription",
                        "submitDateTime", "docTypeCode"]
        available_cols = [c for c in display_cols if c in df.columns]
        print(f"\n{df[available_cols].to_string(index=False)}")

        # CSV保存
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        save_path = EDINET_DATA_DIR / f"edinet_docs_{timestamp}.csv"
        df.to_csv(save_path, index=False, encoding="utf-8-sig")
        print(f"\n保存完了: {save_path}")

        # ダウンロードオプション
        if args.download:
            print("\n書類のダウンロードを開始...")
            doc_dir = EDINET_DATA_DIR / "documents"
            doc_dir.mkdir(exist_ok=True)
            for _, row in df.iterrows():
                doc_id = row.get("docID")
                if doc_id:
                    download_document(doc_id, doc_dir, args.doc_format)
                    time.sleep(REQUEST_INTERVAL)
    else:
        print("\n該当する書類はありません")


if __name__ == "__main__":
    main()
