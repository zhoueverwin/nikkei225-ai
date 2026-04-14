"""
マクロ経済データ取得スクリプト

e-Stat API と日本銀行の時系列データから、主要マクロ経済指標を取得します。

データソース:
    1. e-Stat（政府統計の総合窓口）- GDP, CPI, 貿易統計など
    2. 日本銀行 時系列統計データ - 金利, 短観, マネーストックなど

前提条件:
    - e-Stat API: https://www.e-stat.go.jp/api/ でAPIキーを取得（無料）
    - 日銀データ: APIキー不要（CSVダウンロード）

必要パッケージ:
    pip install requests pandas

使い方:
    python fetch_macro.py --estat-cpi               # CPI（消費者物価指数）
    python fetch_macro.py --estat-gdp               # GDP統計
    python fetch_macro.py --estat-trade              # 貿易統計
    python fetch_macro.py --boj-rates                # 日銀金利データ
    python fetch_macro.py --boj-tankan               # 短観
    python fetch_macro.py --all                      # 全データ取得
"""

import argparse
import io
import time
from datetime import datetime

import pandas as pd
import requests

from config import ESTAT_API_KEY, MACRO_DATA_DIR, REQUEST_INTERVAL

# =============================================================================
# e-Stat API
# =============================================================================

ESTAT_API_BASE = "https://api.e-stat.go.jp/rest/3.0/app/json"

# 主要統計テーブルID（e-Statの統計表ID）
ESTAT_TABLES = {
    "cpi": {
        "name": "消費者物価指数（CPI）",
        "statsDataId": "0003427113",  # CPI月次
        "description": "総合指数、生鮮食品除く総合、食料、住居など",
    },
    "gdp": {
        "name": "国内総生産（GDP）",
        "statsDataId": "0003109741",  # GDP四半期
        "description": "実質GDP、名目GDP、成長率など",
    },
    "trade": {
        "name": "貿易統計",
        "statsDataId": "0003127042",  # 貿易統計概況
        "description": "輸出入額、貿易収支など",
    },
    "employment": {
        "name": "労働力調査",
        "statsDataId": "0003143513",  # 完全失業率など
        "description": "完全失業率、就業者数など",
    },
    "iip": {
        "name": "鉱工業生産指数",
        "statsDataId": "0003127148",
        "description": "鉱工業生産指数（IIP）",
    },
}


def check_estat_api_key():
    """e-Stat APIキーの確認"""
    if not ESTAT_API_KEY:
        print("=" * 60)
        print("エラー: ESTAT_API_KEY が設定されていません")
        print()
        print("以下の手順でAPIキーを取得してください:")
        print("1. https://www.e-stat.go.jp/api/ にアクセス")
        print("2. 「ユーザ登録」からアカウントを作成")
        print("3. ログイン後「マイページ」→「API機能（アプリケーションID）」")
        print("4. アプリケーションIDを発行")
        print("5. config.py の ESTAT_API_KEY に設定、または環境変数を設定:")
        print('   export ESTAT_API_KEY="your_api_key_here"')
        print("=" * 60)
        return False
    return True


def fetch_estat_data(stats_data_id: str, params: dict = None) -> pd.DataFrame:
    """
    e-Stat APIからデータを取得

    Parameters:
        stats_data_id: 統計表ID
        params: 追加パラメータ
    """
    url = f"{ESTAT_API_BASE}/getStatsData"
    base_params = {
        "appId": ESTAT_API_KEY,
        "statsDataId": stats_data_id,
        "lang": "J",
        "metaGetFlg": "Y",
        "cntGetFlg": "N",
    }
    if params:
        base_params.update(params)

    print(f"  e-Stat API からデータ取得中 (ID: {stats_data_id})...")
    response = requests.get(url, params=base_params, timeout=60)
    response.raise_for_status()
    data = response.json()

    # エラーチェック
    result_info = data.get("GET_STATS_DATA", {}).get("RESULT", {})
    status = result_info.get("STATUS")
    if status != 0:
        error_msg = result_info.get("ERROR_MSG", "不明なエラー")
        print(f"  APIエラー: {error_msg}")
        return pd.DataFrame()

    # データ抽出
    stat_data = data.get("GET_STATS_DATA", {}).get("STATISTICAL_DATA", {})
    data_obj = stat_data.get("DATA_INF", {}).get("VALUE", [])

    if not data_obj:
        print("  データが空です")
        return pd.DataFrame()

    df = pd.DataFrame(data_obj)
    print(f"  {len(df)} 行のデータを取得")
    return df


def fetch_estat_stats_list(keyword: str) -> pd.DataFrame:
    """
    e-Statで統計表を検索

    Parameters:
        keyword: 検索キーワード
    """
    url = f"{ESTAT_API_BASE}/getStatsList"
    params = {
        "appId": ESTAT_API_KEY,
        "lang": "J",
        "searchWord": keyword,
        "limit": 20,
    }

    print(f"  '{keyword}' で統計表を検索中...")
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    data = response.json()

    tables = data.get("GET_STATS_LIST", {}).get("DATALIST_INF", {}).get("TABLE_INF", [])
    if not tables:
        print("  該当する統計表がありません")
        return pd.DataFrame()

    results = []
    for t in tables:
        results.append({
            "statsDataId": t.get("@id", ""),
            "statName": t.get("STAT_NAME", {}).get("$", ""),
            "title": t.get("TITLE", {}).get("$", "") if isinstance(t.get("TITLE"), dict) else t.get("TITLE", ""),
            "cycle": t.get("CYCLE", ""),
            "surveyDate": t.get("SURVEY_DATE", ""),
        })

    df = pd.DataFrame(results)
    print(f"  {len(df)} 件の統計表を検出")
    return df


# =============================================================================
# 日本銀行 時系列統計データ
# =============================================================================

BOJ_BASE_URL = "https://www.stat-search.boj.or.jp/ssi/mtshtml"

# 主要な日銀時系列データのコード
BOJ_SERIES = {
    "call_rate": {
        "name": "コールレート（無担保翌日物）",
        "url": "https://www.stat-search.boj.or.jp/ssi/cgi-bin/famecgi2?cgi=$nme_a000&lstID=&lstID=FM01'STRACLUCON",
        "csv_url": "https://www.stat-search.boj.or.jp/ssi/mtshtml/fm01_m_1.html",
        "description": "短期金利の指標",
    },
    "monetary_base": {
        "name": "マネタリーベース",
        "url": "https://www.stat-search.boj.or.jp/ssi/mtshtml/bs01_m_1.html",
        "description": "日銀当座預金残高、流通現金",
    },
    "tankan_di": {
        "name": "全国企業短期経済観測調査（短観）業況判断DI",
        "description": "大企業・製造業のDI等",
    },
}


def fetch_boj_data_csv(data_type: str = "rates") -> pd.DataFrame:
    """
    日本銀行から時系列データをCSVで取得

    注意: 日銀のサイト構造は変更される場合があります。
    手動取得の場合: https://www.stat-search.boj.or.jp/ にアクセスし、
    「主要時系列統計データ表」から目的のデータを選択してCSVダウンロード。
    """
    # 日銀の主要時系列データ表ページ
    urls = {
        "rates": "https://www.stat-search.boj.or.jp/ssi/mtshtml/fm01_m_1.html",
        "monetary": "https://www.stat-search.boj.or.jp/ssi/mtshtml/bs01_m_1.html",
    }

    url = urls.get(data_type)
    if not url:
        print(f"  未対応のデータタイプ: {data_type}")
        return pd.DataFrame()

    print(f"  日銀データ取得中: {data_type}...")
    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()

        # HTMLテーブルを解析
        dfs = pd.read_html(io.StringIO(response.text))
        if dfs:
            df = dfs[0]
            print(f"  {len(df)} 行のデータを取得")
            return df
        else:
            print("  テーブルデータが見つかりません")
            return pd.DataFrame()
    except Exception as e:
        print(f"  取得失敗: {e}")
        print("  手動取得をお勧めします: https://www.stat-search.boj.or.jp/")
        return pd.DataFrame()


def fetch_boj_time_series_search(series_code: str) -> pd.DataFrame:
    """
    日銀時系列統計データ検索サイトからデータ取得

    series_code例:
        FM01'STRACLUCON - コールレート
        FM02'DTDBNTGBON  - 国債利回り
    """
    url = "https://www.stat-search.boj.or.jp/ssi/cgi-bin/famecgi2"
    params = {
        "cgi": "$nme_a000",
        "lstID": series_code,
    }

    print(f"  日銀時系列データ取得: {series_code}...")
    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()

        dfs = pd.read_html(io.StringIO(response.text))
        if dfs:
            return dfs[0]
        return pd.DataFrame()
    except Exception as e:
        print(f"  取得失敗: {e}")
        return pd.DataFrame()


def save_data(df: pd.DataFrame, filename: str) -> str:
    """データをCSVで保存"""
    filepath = MACRO_DATA_DIR / f"{filename}.csv"
    df.to_csv(filepath, index=False, encoding="utf-8-sig")
    print(f"  保存完了: {filepath}")
    return str(filepath)


def main():
    parser = argparse.ArgumentParser(description="マクロ経済データ取得ツール")

    # e-Stat系
    parser.add_argument("--estat-cpi", action="store_true", help="CPI（消費者物価指数）")
    parser.add_argument("--estat-gdp", action="store_true", help="GDP統計")
    parser.add_argument("--estat-trade", action="store_true", help="貿易統計")
    parser.add_argument("--estat-employment", action="store_true", help="労働力調査")
    parser.add_argument("--estat-iip", action="store_true", help="鉱工業生産指数")
    parser.add_argument("--estat-search", type=str, help="e-Statで統計表を検索")

    # 日銀系
    parser.add_argument("--boj-rates", action="store_true", help="日銀金利データ")
    parser.add_argument("--boj-monetary", action="store_true", help="マネタリーベース")

    # 共通
    parser.add_argument("--all", action="store_true", help="全データ取得")
    parser.add_argument("--list-tables", action="store_true", help="利用可能な統計表一覧")

    args = parser.parse_args()

    print("=" * 60)
    print("マクロ経済データ取得")
    print("=" * 60)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 統計表一覧
    if args.list_tables:
        print("\n[e-Stat 対応統計表]")
        for key, info in ESTAT_TABLES.items():
            print(f"  --estat-{key}: {info['name']} (ID: {info['statsDataId']})")
            print(f"    {info['description']}")
        print("\n[日本銀行データ]")
        for key, info in BOJ_SERIES.items():
            print(f"  {key}: {info['name']}")
            print(f"    {info['description']}")
        return

    # e-Stat データ取得
    estat_targets = {}
    if args.all or args.estat_cpi:
        estat_targets["cpi"] = ESTAT_TABLES["cpi"]
    if args.all or args.estat_gdp:
        estat_targets["gdp"] = ESTAT_TABLES["gdp"]
    if args.all or args.estat_trade:
        estat_targets["trade"] = ESTAT_TABLES["trade"]
    if args.estat_employment:
        estat_targets["employment"] = ESTAT_TABLES["employment"]
    if args.estat_iip:
        estat_targets["iip"] = ESTAT_TABLES["iip"]

    if estat_targets:
        if not check_estat_api_key():
            print("\ne-Stat データはスキップします")
        else:
            for key, info in estat_targets.items():
                print(f"\n--- {info['name']} ---")
                df = fetch_estat_data(info["statsDataId"])
                if not df.empty:
                    save_data(df, f"estat_{key}_{timestamp}")
                time.sleep(REQUEST_INTERVAL)

    # e-Stat 検索
    if args.estat_search:
        if check_estat_api_key():
            df = fetch_estat_stats_list(args.estat_search)
            if not df.empty:
                print(df.to_string(index=False))
                save_data(df, f"estat_search_{timestamp}")

    # 日銀データ取得
    if args.all or args.boj_rates:
        print(f"\n--- コールレート・金利データ ---")
        df = fetch_boj_data_csv("rates")
        if not df.empty:
            save_data(df, f"boj_rates_{timestamp}")
        time.sleep(REQUEST_INTERVAL)

    if args.all or args.boj_monetary:
        print(f"\n--- マネタリーベース ---")
        df = fetch_boj_data_csv("monetary")
        if not df.empty:
            save_data(df, f"boj_monetary_{timestamp}")

    if not any(vars(args).values()):
        parser.print_help()
        print("\nヒント: --list-tables で利用可能な統計表を確認できます")


if __name__ == "__main__":
    main()
