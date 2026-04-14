"""
株価データ取得スクリプト

yfinanceを使って日経225構成銘柄の株価データを取得します。
APIキー不要で無料で利用できます。

必要パッケージ:
    pip install yfinance pandas

使い方:
    python fetch_stock_prices.py                          # 全銘柄取得
    python fetch_stock_prices.py --codes 7203 6758 8306   # 特定銘柄のみ
    python fetch_stock_prices.py --sector 電気機器         # セクター指定
    python fetch_stock_prices.py --start 2024-01-01 --end 2025-03-31
"""

import argparse
import time
import sys
from datetime import datetime, timedelta

import pandas as pd
import yfinance as yf

from config import STOCK_DATA_DIR, DEFAULT_START_DATE, DEFAULT_END_DATE, REQUEST_INTERVAL
from nikkei225_list import NIKKEI225_STOCKS, get_code_name_dict, get_sector_dict


def fetch_single_stock(code: str, start: str, end: str) -> pd.DataFrame:
    """単一銘柄の株価データを取得"""
    ticker = f"{code}.T"
    try:
        stock = yf.Ticker(ticker)
        df = stock.history(start=start, end=end)
        if df.empty:
            print(f"  警告: {code} のデータが空です")
            return pd.DataFrame()
        df["Code"] = code
        df["Ticker"] = ticker
        df.index.name = "Date"
        return df
    except Exception as e:
        print(f"  エラー: {code} の取得に失敗 - {e}")
        return pd.DataFrame()


def fetch_multiple_stocks(codes: list, start: str, end: str) -> pd.DataFrame:
    """複数銘柄の株価データを一括取得（yfinance の download を使用）"""
    tickers = [f"{code}.T" for code in codes]
    ticker_str = " ".join(tickers)

    print(f"  {len(tickers)}銘柄を一括ダウンロード中...")
    try:
        df = yf.download(ticker_str, start=start, end=end, group_by="ticker", threads=True)
        return df
    except Exception as e:
        print(f"  一括ダウンロード失敗: {e}")
        print("  個別取得に切り替えます...")
        return fetch_stocks_individually(codes, start, end)


def fetch_stocks_individually(codes: list, start: str, end: str) -> pd.DataFrame:
    """個別に株価データを取得してまとめる"""
    code_name = get_code_name_dict()
    all_data = []
    total = len(codes)

    for i, code in enumerate(codes, 1):
        name = code_name.get(code, "不明")
        print(f"  [{i}/{total}] {code} {name} を取得中...")
        df = fetch_single_stock(code, start, end)
        if not df.empty:
            all_data.append(df)
        time.sleep(REQUEST_INTERVAL)

    if all_data:
        return pd.concat(all_data)
    return pd.DataFrame()


def fetch_nikkei225_index(start: str, end: str) -> pd.DataFrame:
    """日経225指数自体の取得"""
    print("日経225指数を取得中...")
    ticker = yf.Ticker("^N225")
    df = ticker.history(start=start, end=end)
    df.index.name = "Date"
    return df


def save_data(df: pd.DataFrame, filename: str, fmt: str = "csv"):
    """データを保存"""
    filepath = STOCK_DATA_DIR / f"{filename}.{fmt}"
    if fmt == "csv":
        df.to_csv(filepath, encoding="utf-8-sig")
    elif fmt == "parquet":
        df.to_parquet(filepath)
    print(f"  保存完了: {filepath}")
    return filepath


def main():
    parser = argparse.ArgumentParser(description="日経225 株価データ取得ツール")
    parser.add_argument("--codes", nargs="+", help="取得する証券コード（例: 7203 6758）")
    parser.add_argument("--sector", type=str, help="セクター名で絞り込み（例: 電気機器）")
    parser.add_argument("--start", type=str, default=DEFAULT_START_DATE, help="取得開始日 (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, default=DEFAULT_END_DATE, help="取得終了日 (YYYY-MM-DD)")
    parser.add_argument("--index", action="store_true", help="日経225指数も取得")
    parser.add_argument("--individual", action="store_true", help="個別取得モード（遅いが安定）")
    parser.add_argument("--format", choices=["csv", "parquet"], default="csv", help="出力形式")

    args = parser.parse_args()

    # 取得対象の決定
    if args.codes:
        codes = args.codes
        label = "selected"
    elif args.sector:
        sectors = get_sector_dict()
        if args.sector not in sectors:
            print(f"エラー: セクター '{args.sector}' が見つかりません")
            print(f"利用可能なセクター: {', '.join(sectors.keys())}")
            sys.exit(1)
        codes = [code for code, _ in sectors[args.sector]]
        label = args.sector.replace("/", "_")
    else:
        codes = [code for code, _, _ in NIKKEI225_STOCKS]
        label = "nikkei225_all"

    print(f"=" * 60)
    print(f"株価データ取得")
    print(f"  対象銘柄数: {len(codes)}")
    print(f"  期間: {args.start} ~ {args.end}")
    print(f"=" * 60)

    # 株価データ取得
    if args.individual or len(codes) <= 5:
        df = fetch_stocks_individually(codes, args.start, args.end)
    else:
        df = fetch_multiple_stocks(codes, args.start, args.end)

    if not df.empty:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"stock_prices_{label}_{timestamp}"
        save_data(df, filename, args.format)
        print(f"\n取得完了: {len(df)} 行のデータ")
    else:
        print("\nデータを取得できませんでした")

    # 日経225指数
    if args.index:
        print()
        idx_df = fetch_nikkei225_index(args.start, args.end)
        if not idx_df.empty:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            save_data(idx_df, f"nikkei225_index_{timestamp}", args.format)


if __name__ == "__main__":
    main()
