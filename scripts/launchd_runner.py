#!/usr/bin/env python3
"""Wrapper for launchd jobs.

Avoids invoking /bin/zsh from launchd (macOS Tahoe TCC blocks shell
access to user files unless the shell binary itself is granted Full
Disk Access). Instead, this Python script is invoked directly via
`.venv/bin/python`, which is a user-space binary that's easy to grant
FDA to.

Responsibilities:
  - Load .env.local into the process environment
  - Chdir to project root
  - Run one of the named job recipes, sequencing commands as needed
  - Tee stdout/stderr to logs/<job>_<YYYY-MM-DD>.log

Usage:
  python scripts/launchd_runner.py <job-name>

Job names: daily-sync | intraday-sync | tdnet-hourly | weekly-sync | gpif-quarterly
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PYTHON = str(PROJECT / ".venv" / "bin" / "python")


def load_env() -> None:
    env_file = PROJECT / ".env.local"
    if not env_file.exists():
        return
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]
        os.environ.setdefault(key, val)


def run(cmd: list[str], log_file) -> int:
    log_file.write(f"\n$ {' '.join(cmd)}\n")
    log_file.flush()
    return subprocess.call(cmd, stdout=log_file, stderr=subprocess.STDOUT, cwd=PROJECT)


JOBS = {
    "daily-sync": [
        [PYTHON, "sync_all.py", "--resume"],
    ],
    "tdnet-hourly": [
        [PYTHON, "sync_all.py", "--step", "kessan", "--resume"],
        [PYTHON, "sync_all.py", "--step", "ir", "--resume"],
    ],
    "weekly-sync": [
        [PYTHON, "scripts/sync_jpx_flows.py"],
        [PYTHON, "migrations/load_json_caches.py"],
        [PYTHON, "scripts/sync_market_caps.py"],
    ],
    "gpif-quarterly": [
        [PYTHON, "fetch_gpif.py"],
        [PYTHON, "migrations/load_json_caches.py"],
    ],
    "intraday-sync": [
        [
            PYTHON,
            "-c",
            (
                "import os; os.environ['ALLOW_INTRADAY_TODAY']='1'; "
                "from pipeline.db import get_connection; "
                "from pipeline.sync_stock_prices import sync_multiple; "
                "conn=get_connection(); "
                "codes=[r['id'] for r in conn.execute("
                "\"SELECT id FROM companies WHERE is_nikkei225=1\""
                ").fetchall()]; "
                "conn.close(); "
                "sync_multiple(codes, days=2)"
            ),
        ],
    ],
}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in JOBS:
        print(f"usage: launchd_runner.py <{'|'.join(JOBS)}>", file=sys.stderr)
        return 2

    job = sys.argv[1]
    load_env()

    if job == "intraday-sync":
        os.environ["ALLOW_INTRADAY_TODAY"] = "1"

    log_dir = PROJECT / "logs"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / f"{job.replace('-', '_')}_{date.today():%Y-%m-%d}.log"

    with log_path.open("a", buffering=1) as log:
        log.write(f"\n=== launchd_runner: job={job} pid={os.getpid()} ===\n")
        for cmd in JOBS[job]:
            rc = run(cmd, log)
            log.write(f"--> exit={rc}\n")
            if rc != 0:
                return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
