# 日経225 データ取得ツール

日経225構成銘柄に関する各種データを取得するPythonスクリプト集です。

## セットアップ

### 1. 仮想環境の作成とパッケージインストール

```bash
cd ~/Desktop/nikkei225_data_tools
bash setup.sh
```

または手動で:

```bash
cd ~/Desktop/nikkei225_data_tools
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

以降、スクリプト実行前は必ず仮想環境を有効化してください:

```bash
source .venv/bin/activate
```

### 2. APIキーの取得と設定

#### yfinance（株価データ）
- **APIキー不要** - そのまま利用できます

#### EDINET API（有価証券報告書）
1. https://disclosure2dl.edinet-fsa.go.jp/guide/static/register にアクセス
2. 利用者情報を入力して「送信」
3. メールで届くAPIキーを確認
4. 設定方法（いずれか）:
   - `config.py` の `EDINET_API_KEY` に直接入力
   - 環境変数: `export EDINET_API_KEY="取得したキー"`

#### J-Quants API（JPX公式株価データ）※オプション
1. https://jpx-jquants.com/ にアクセス
2. 無料アカウントを作成
3. `config.py` の `JQUANTS_MAIL_ADDRESS` と `JQUANTS_PASSWORD` を設定

#### e-Stat API（政府統計データ）
1. https://www.e-stat.go.jp/api/ にアクセス
2. 「ユーザ登録」からアカウント作成
3. ログイン → 「マイページ」→「API機能」→ アプリケーションID発行
4. 設定方法（いずれか）:
   - `config.py` の `ESTAT_API_KEY` に直接入力
   - 環境変数: `export ESTAT_API_KEY="取得したID"`

#### 日本銀行データ
- **APIキー不要** - HTMLテーブルから自動取得

#### TDnet（適時開示）
- **APIキー不要** - Webスクレイピングで取得

---

## 使い方

### 株価データ取得 (`fetch_stock_prices.py`)

```bash
# 全銘柄の株価を一括取得
python fetch_stock_prices.py

# 特定銘柄のみ取得
python fetch_stock_prices.py --codes 7203 6758 8306

# セクター指定
python fetch_stock_prices.py --sector 電気機器

# 期間指定
python fetch_stock_prices.py --start 2024-01-01 --end 2025-03-31

# 日経225指数も取得
python fetch_stock_prices.py --index

# 出力形式をParquetに
python fetch_stock_prices.py --format parquet
```

### EDINET 財務データ取得 (`fetch_edinet.py`)

```bash
# 特定日の書類一覧（日経225銘柄のみ）
python fetch_edinet.py --date 2025-03-31

# 期間指定で取得
python fetch_edinet.py --date-range 2025-03-01 2025-03-31

# 企業名で検索
python fetch_edinet.py --date 2025-06-30 --search トヨタ

# 有価証券報告書のPDFをダウンロード
python fetch_edinet.py --date 2025-06-30 --download --doc-format 2

# 四半期報告書を取得
python fetch_edinet.py --date 2025-06-30 --doc-type 130
```

### TDnet 適時開示取得 (`fetch_tdnet.py`)

```bash
# 本日の開示一覧
python fetch_tdnet.py --today

# 日経225銘柄のみ
python fetch_tdnet.py --today --nikkei-only

# 決算短信のみ
python fetch_tdnet.py --today --earnings-only

# PDFもダウンロード
python fetch_tdnet.py --today --nikkei-only --download-pdfs

# 日付指定
python fetch_tdnet.py --date 20250328
```

### マクロ経済データ取得 (`fetch_macro.py`)

```bash
# 利用可能な統計表一覧
python fetch_macro.py --list-tables

# CPI（消費者物価指数）
python fetch_macro.py --estat-cpi

# GDP
python fetch_macro.py --estat-gdp

# 日銀金利データ
python fetch_macro.py --boj-rates

# 全データ一括取得
python fetch_macro.py --all

# e-Statで統計表を検索
python fetch_macro.py --estat-search "消費者物価"
```

---

## ファイル構成

```
nikkei225_data_tools/
├── config.py              # APIキー・共通設定
├── nikkei225_list.py      # 日経225構成銘柄リスト
├── fetch_stock_prices.py  # 株価データ取得
├── fetch_edinet.py        # EDINET財務データ取得
├── fetch_tdnet.py         # TDnet適時開示取得
├── fetch_macro.py         # マクロ経済データ取得
├── requirements.txt       # 依存パッケージ
├── README.md              # このファイル
└── data/                  # 取得データ保存先（自動作成）
    ├── stock_prices/
    ├── edinet/
    ├── tdnet/
    └── macro/
```

## 注意事項

- 各APIの利用規約を確認の上ご利用ください
- 過度なリクエストを避けるため、`config.py` の `REQUEST_INTERVAL` で間隔を調整できます
- 日経225の構成銘柄は定期入替があります。`nikkei225_list.py` は随時更新してください
- TDnetスクレイピングはサイト構造変更で動作しなくなる場合があります
