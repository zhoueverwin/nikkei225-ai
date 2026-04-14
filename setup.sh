#!/bin/bash
# 日経225データ取得ツール - セットアップスクリプト
# 使い方: bash setup.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

echo "============================================"
echo "  日経225データ取得ツール セットアップ"
echo "============================================"

# Python確認
if command -v python3 &> /dev/null; then
    PYTHON=python3
elif command -v python &> /dev/null; then
    PYTHON=python
else
    echo "エラー: Python が見つかりません。Python 3.9以上をインストールしてください。"
    exit 1
fi

echo "Python: $($PYTHON --version)"

# 仮想環境作成
if [ -d "$VENV_DIR" ]; then
    echo "既存の仮想環境を検出: $VENV_DIR"
else
    echo "仮想環境を作成中..."
    $PYTHON -m venv "$VENV_DIR"
    echo "仮想環境を作成しました: $VENV_DIR"
fi

# 仮想環境を有効化
source "$VENV_DIR/bin/activate"
echo "仮想環境を有効化しました"

# パッケージインストール
echo "パッケージをインストール中..."
pip install --upgrade pip -q
pip install -r "$SCRIPT_DIR/requirements.txt" -q

echo ""
echo "============================================"
echo "  セットアップ完了!"
echo "============================================"
echo ""
echo "使い方:"
echo "  1. 仮想環境を有効化:"
echo "     source $VENV_DIR/bin/activate"
echo ""
echo "  2. スクリプトを実行:"
echo "     python fetch_stock_prices.py --codes 9434 9984"
echo "     python fetch_edinet.py --date 2025-06-30"
echo "     python fetch_tdnet.py --today"
echo "     python fetch_macro.py --all"
echo ""
echo "  3. 仮想環境を終了:"
echo "     deactivate"
echo ""
