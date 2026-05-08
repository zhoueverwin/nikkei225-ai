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

---

# Data sync architecture (English)

This section documents how the SaaS keeps data fresh, how to operate it on
MacBook-as-server (MVP phase), and the migration path to GitHub Actions
when usage grows.

## Two layers of "freshness"

| Layer | Purpose | Mechanism | Frequency |
|---|---|---|---|
| **Historical (authoritative)** | OHLCV history, EDINET filings, TDnet docs, financials, narrative | DB writes via `pipeline/sync_*.py`, `fetch_*.py` | once/day after market close |
| **Live (transient)** | Current ticker price on stock detail pages | `/api/stock/{code}/live` endpoint, in-memory cache | per user request, 60s TTL |

The historical layer is the source of truth — it survives restarts, gets
queried by the chat agent, drives charts. The live layer is for UX feel only;
no DB writes, evaporates on backend restart.

## Live price endpoint (Option A — MVP recommended)

`GET /api/stock/{code}/live` returns:

```json
{
  "code": "9984",
  "price": 6424.0,
  "previous_close": 5425.0,
  "change": 999.0,
  "change_pct": 18.41,
  "positive": true,
  "as_of": "2026-05-07 22:40:00",
  "stale": false
}
```

- **Backend**: `server.py` calls `yfinance.Ticker.fast_info` and caches result
  for 60 seconds in-memory (`_LIVE_PRICE_CACHE` dict).
- **Falls back** to last DB close on yfinance failure with `stale=true`.
- **Rate-bound by user activity**, not stock count: 50 users × 1 page-view each
  = 50 unique tickers × 1 fetch / 60s = ~50 calls/min ≈ 3K/hr (safe under
  yfinance's ~2-5K/hr cap). At 500+ concurrent users you may need provider switch.
- **Frontend usage**: poll every 30-60s while `document.visibilityState ===
  "visible"`. Pause when tab hidden to save quota.

## Daily price sync (post-market-close)

`pipeline/sync_stock_prices.py` runs once per weekday after TSE close (15:30 JST).

Two safeguards we added during the migration:
1. **End-date inclusive fix**: `yfinance.history(end=...)` is exclusive in
   yfinance API; we use `end=tomorrow` so today's bar is included.
2. **In-session guard**: skips today's row if current time < 15:35 JST so
   intraday snapshots don't overwrite a final close.

## MacBook-as-server (current MVP setup)

Cron is wired via **5 macOS launchd jobs**:

| Plist | Schedule | Purpose |
|---|---|---|
| `scripts/com.nikkei225.daily-sync.plist` | weekdays **16:30 JST** | Full sync after TSE close — official close prices, EDINET/TDnet new filings, calendar (`sync_all.py`) |
| `scripts/com.nikkei225.intraday-sync.plist` | weekdays hourly **09:15–15:15 JST** | Refreshes today's row in `stock_prices` with current snapshot (`ALLOW_INTRADAY_TODAY=1`). ~1,400 yfinance calls/day. |
| `scripts/com.nikkei225.tdnet-hourly.plist` | weekdays hourly **09:30–15:30 JST + 17:00, 18:00** | TDnet kessan + IR pull (`sync_all.py --step kessan` then `--step ir`). New filings appear within ~1h, not next day. |
| `scripts/com.nikkei225.weekly-sync.plist` | **Sundays 10:00 JST** | JPX investor flows + market caps. Runs `sync_jpx_flows.py` → `load_json_caches.py` → `sync_market_caps.py`. |
| `scripts/com.nikkei225.gpif-quarterly.plist` | **5th of each month 10:00 JST** | GPIF quarterly portfolio. Monthly cadence is harmless (idempotent); covers the quarterly publication ~60 days after quarter-end. |

### Architecture: why every plist calls a Python wrapper

Each plist's `ProgramArguments` is just:

```
.venv/bin/python  scripts/launchd_runner.py  <job-name>
```

**No shell, no `source .venv/bin/activate`, no `source .env.local`.** The
runner does all of that in Python:

1. Loads `.env.local` into the process environment.
2. `chdir`s to the project root.
3. Looks up the command sequence for `<job-name>` in a dispatch dict.
4. Runs each command, tee'ing stdout/stderr to `logs/<job>_<YYYY-MM-DD>.log`.

**Why this design:** macOS 15 (Tahoe) TCC blocks launchd-spawned `/bin/zsh`
from reading user-owned files unless `/bin/zsh` itself is granted Full Disk
Access — and granting FDA to a system binary via the GUI picker is
impractical (system paths are hidden from the file dialog). Calling a
user-space binary (`.venv/bin/python`) directly sidesteps the issue: that
binary is easy to grant FDA to if needed, and on most Macs it isn't even
required because user-space binaries have broader default access than
`/bin/zsh` does.

When adding a new scheduled job: add a recipe to `JOBS` in
`scripts/launchd_runner.py`, then create a plist that points at it.

### How they work together

- **09:00 JST** — TSE opens. `stock_prices` row for today doesn't exist yet.
- **09:15 JST** — Intraday sync writes today's row with the 09:15 snapshot.
- **10:15, 11:15, ..., 15:15 JST** — Subsequent hourly syncs overwrite today's row with later snapshots.
- **15:30 JST** — TSE closes. Today's row now reflects the 15:15 snapshot (close to but not the official close).
- **16:30 JST** — Daily sync runs, writes the official end-of-day close (final value for today).
- After 16:30 JST, today's row is final and never gets overwritten again.

→ During market hours, dashboards (heatmap, treemap) show prices that are at most ~1 hour stale.
→ The `/api/stock/{code}/live` endpoint always returns sub-60-second-fresh prices via on-demand yfinance fetch.

### Loading all launchd jobs (run once)

The plists hard-code `/Users/apple/nikkei225_data_tools` paths. If the
repo lives elsewhere, edit the plists first or sed-replace the paths.

```bash
# Copy all 5 plists into ~/Library/LaunchAgents/ (copy, not symlink — launchd
# can be picky about plist permissions on symlinks)
cp scripts/com.nikkei225.*.plist ~/Library/LaunchAgents/

# Load each (idempotent — unload first in case a previous version was loaded)
for f in ~/Library/LaunchAgents/com.nikkei225.*.plist; do
  launchctl unload "$f" 2>/dev/null
  launchctl load "$f"
done

# Verify all 5 are loaded:
launchctl list | grep nikkei225
# Expected (PID column = "-" when idle, exit column = 0):
#   - com.nikkei225.daily-sync
#   - com.nikkei225.intraday-sync
#   - com.nikkei225.tdnet-hourly
#   - com.nikkei225.weekly-sync
#   - com.nikkei225.gpif-quarterly

# Manually fire any job for testing (kickstart -k force-restarts a running one):
launchctl kickstart -k gui/$(id -u)/com.nikkei225.intraday-sync

# Tail the runner log to see what it actually ran:
tail -f logs/intraday_sync_$(date +%Y-%m-%d).log
```

After a repo move, paths inside the venv (`.venv/bin/activate`,
`.venv/pyvenv.cfg`) and inside the plists need to be updated to the new
absolute path before `launchctl load` works. Easiest way:

```bash
# Patch venv activate scripts (preserves installed packages)
perl -i -pe 's|/Users/apple/OLD_PATH|/Users/apple/NEW_PATH|g' \
  .venv/bin/activate .venv/bin/activate.csh .venv/bin/activate.fish .venv/pyvenv.cfg

# Patch plists, reinstall, reload
perl -i -pe 's|/Users/apple/OLD_PATH|/Users/apple/NEW_PATH|g' scripts/com.nikkei225.*.plist
cp scripts/com.nikkei225.*.plist ~/Library/LaunchAgents/
for f in ~/Library/LaunchAgents/com.nikkei225.*.plist; do
  launchctl unload "$f" 2>/dev/null; launchctl load "$f"
done
```

### Manual override of the in-session guard

If you ever need to run a manual sync that should write today's row before market close:

```bash
ALLOW_INTRADAY_TODAY=1 python pipeline/sync_stock_prices.py --all
```

Without that env var, the guard drops today's row to prevent accidentally overwriting a final close with an intraday snapshot.

### Required Mac power settings

```bash
# Prevent automatic sleep when plugged in (System Settings → Battery → Power Adapter):
#   ✓ "Prevent automatic sleeping when display is off"
#   ✓ "Wake for network access"

# Verify launchd job is loaded:
launchctl list | grep nikkei225

# Manually trigger a sync (for testing):
launchctl start com.nikkei225.daily-sync
```

### IMPORTANT setup gotchas

1. **Repo location: keep it out of iCloud-synced directories AND out of
   `~/Desktop`, `~/Documents`, `~/Downloads`.** On modern macOS those folders
   are protected by stricter TCC than the rest of `~/`, and launchd jobs
   will hit "Operation not permitted" when reading project files. iCloud
   sync of `~/Desktop` can also corrupt the SQLite fallback DB
   (`data/nikkei225ai.db`) under heavy writes. Recommended location:
   `~/nikkei225_data_tools/` (a top-level directory under `$HOME`). Disable
   iCloud Desktop & Documents sync if it's enabled (System Settings → Apple
   Account → iCloud → Drive → Sync this Mac).

2. **macOS Tahoe (15.x) TCC + launchd.** launchd-spawned processes do NOT
   inherit Terminal.app's Full Disk Access. If you ever revert to a
   shell-based plist (`/bin/zsh -lc "..."`), every job will fail with
   `getcwd: cannot access parent directories: Operation not permitted` and
   `zsh:source:1: operation not permitted: .venv/bin/activate`. The
   workaround currently in use: don't use a shell — call `.venv/bin/python
   scripts/launchd_runner.py <job>` directly. The runner handles env
   loading, chdir, and command sequencing. See "Architecture" subsection
   above. If you must restore the shell-based version for some reason, you
   need to grant Full Disk Access to `/bin/zsh`, which requires dragging it
   from a Finder window with hidden files visible (`⌘⇧.`) — system binaries
   are hidden from the standard file picker.

3. **Time zone matters.** launchd's `StartCalendarInterval` uses the laptop's
   *local* time zone. If you travel through time zones, the sync fires at the
   wrong wall-clock time vs JST. For best results, set the Mac to JST while
   running as a server.

4. **Lid-closed operation.** A MacBook with the lid closed and no external
   display will sleep — sync won't run. Two options:
   - Plug in an external monitor (or use HDMI dummy plug) so the Mac stays
     awake with lid closed.
   - Run `caffeinate -d` in a background process to prevent sleep.

5. **Logs.** Three places to look when debugging:
   - `logs/<job>_<YYYY-MM-DD>.log` — runner output: each command run + exit
     code + sync stdout/stderr. Job names use underscores (e.g.
     `intraday_sync_2026-05-08.log`, `daily_sync_…`, `tdnet_hourly_…`,
     `weekly_sync_…`, `gpif_quarterly_…`).
   - `logs/launchd-<job>-{out,err}.log` — launchd's own capture of the
     ProgramArguments stdout/stderr. Should be empty in normal operation
     (the runner redirects to its own log). If you see TCC / permission
     errors, they show up here, not in the runner log.
   - `launchctl list | grep nikkei225` — exit code column shows the most
     recent run's exit status (0 = success).

6. **Heartbeat into `sync_runs` table.** Each sync writes a row at start +
   end. Query freshness:
   ```sql
   SELECT job_name,
          MAX(finished_at) FILTER (WHERE status='completed') AS last_success,
          NOW() - MAX(finished_at) FILTER (WHERE status='completed') AS staleness
   FROM sync_runs GROUP BY job_name ORDER BY staleness DESC;
   ```

### When to migrate off MacBook-as-server

| Trigger | Migrate now? |
|---|---|
| First paying user signs up | ✅ Yes — 1 hr work, eliminates the "sorry I closed my laptop" risk |
| You travel for >3 days | ✅ Yes — can't trust laptop staying connected |
| Daily data freshness >24h late more than once | ✅ Yes — users will notice |
| You hit 50+ concurrent active users | ✅ Yes — laptop CPU + home Wi-Fi become a bottleneck |
| Still <10 internal/test users, you're at desk daily | ❌ Not yet — laptop is fine |

## Migration path (post-MVP)

### Step 1 — Move scheduling to GitHub Actions (recommended, free)

Create `.github/workflows/sync-prices-daily.yml` (and similar for other
syncs). Cron expressions use UTC; JST = UTC+9.

```yaml
name: Daily price sync (post-TSE-close)
on:
  schedule:
    - cron: "30 6 * * 1-5"   # 06:30 UTC = 15:30 JST, weekdays
  workflow_dispatch:

jobs:
  sync:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.14" }
      - run: pip install -r requirements.txt
      - name: Sync prices
        env:
          DATABASE_URL: ${{ secrets.DATABASE_URL }}
          DB_BACKEND: postgres
        run: python pipeline/sync_stock_prices.py --all
      - name: Notify on failure
        if: failure()
        uses: slackapi/slack-github-action@v1
        with:
          payload: '{"text":"❌ Price sync failed: ${{ github.run_id }}"}'
```

Add `DATABASE_URL` to GitHub repo Settings → Secrets and variables → Actions.

### Step 2 — Recommended workflow set

```
.github/workflows/
├── sync-prices-daily.yml       ← weekdays 16:30 JST     (stock_prices)
├── sync-tdnet-frequent.yml     ← every 60min, 09-21 JST (TDnet kessan + IR)
├── sync-edinet-frequent.yml    ← every 3h business hrs  (yuho/hanki/quarterly)
├── sync-weekly.yml             ← Sunday 10:00 JST       (JPX flows, market caps, calendar)
└── sync-quarterly.yml          ← workflow_dispatch       (GPIF — manual button)
```

Total cost: $0/month (well within free tier). Reliability ~99.9% vs
laptop's ~95%.

### Step 3 — Disable launchd, decommission Mac as server

```bash
launchctl unload ~/Library/LaunchAgents/com.nikkei225.daily-sync.plist
rm ~/Library/LaunchAgents/com.nikkei225.daily-sync.plist
```

### Step 4 (later) — Co-locate backend with database

Backend currently runs locally (or wherever you deploy). When latency
matters (>1k users), deploy backend to Fly.io / Railway in `nrt` region
(Tokyo, same as Supabase). Cuts query latency from ~150ms → ~30ms.

```bash
fly launch --region nrt
fly secrets set DATABASE_URL=...
fly deploy
```

## Data sources & cadence reference

| Source | Script | Frequency | Notes |
|---|---|---|---|
| yfinance / J-Quants (close) | `pipeline/sync_stock_prices.py` | daily 16:30 JST weekdays | official close, written via `sync_all.py` |
| yfinance (intraday) | `pipeline/sync_stock_prices.py` (with `ALLOW_INTRADAY_TODAY=1`) | hourly 09:15–15:15 JST weekdays | snapshot, overwrites today's row |
| EDINET API | `fetch_edinet.py` | every 3h business hrs | yuho/quarterly/hanki |
| TDnet (Yanoshin/Kabutan) | `fetch_tdnet.py` | every 1h, 09-21 JST | kessan + IR events |
| JPX investor flows | `scripts/sync_jpx_flows.py` | weekly Sunday | foreign-investor weekly data |
| GPIF allocations | `fetch_gpif.py` | quarterly manual | scrape from gpif.go.jp |
| yfinance fast_info (live) | `/api/stock/{code}/live` endpoint | per request, cached 60s | NOT a DB write |
| Google News + Yahoo + RSS | `pipeline/news.py` | per chat request | not stored |

## Monitoring

The `sync_runs` table is the single source of truth for sync health.
Build an `/admin/sync-status` page showing per-job last-success time and
staleness. Alert (Slack/email) when any job's staleness exceeds 2× its
expected interval.

```sql
-- Check sync freshness
SELECT job_name,
       MAX(finished_at) FILTER (WHERE status='completed') AS last_success,
       NOW() - MAX(finished_at) FILTER (WHERE status='completed') AS staleness,
       count(*) FILTER (WHERE status='failed' AND started_at > NOW() - INTERVAL '24 hours') AS recent_failures
FROM sync_runs
GROUP BY job_name
ORDER BY staleness DESC;
```
