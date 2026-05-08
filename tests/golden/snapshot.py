"""Golden-snapshot harness for the FastAPI backend.

Workflow:
    # Phase A: record baseline against current SQLite-backed system
    python -m tests.golden.snapshot record

    # Phase B: after switching DB_BACKEND=postgres, verify no drift
    python -m tests.golden.snapshot verify

Records skipped on 5xx responses by default — those are server bugs, not
snapshot tests. Use --include-errors to capture them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests

from tests.golden.endpoints import expand

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "tests" / "golden" / "fixtures"
DEFAULT_BASE = "http://127.0.0.1:8000"

# Fields to mask before diff — values change on every request and aren't
# semantically meaningful. Mask = replace with sentinel "<masked>".
MASK_FIELDS = {
    "generated_at",
    "created_at",
    "updated_at",
    "started_at",
    "finished_at",
    "completed_at",
    "extracted_at",
    "published_at",
    "fetched_at",
    "as_of",
    "timestamp",
    "now",
    "current_time",
    "run_id",
    "request_id",
    "trace_id",
}

# Patterns that look like UUIDs / ISO timestamps — mask these in any field
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
ISO_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")


def mask(value: Any, key: str = "") -> Any:
    """Recursively mask volatile fields. Field names take priority over patterns."""
    if isinstance(value, dict):
        return {k: mask(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, str):
        if key in MASK_FIELDS:
            return "<masked>"
        if UUID_RE.match(value):
            return "<uuid>"
        if ISO_TS_RE.match(value):
            return "<timestamp>"
    return value


def fetch(base_url: str, method: str, path: str, params: dict, timeout: float = 30.0) -> dict:
    url = f"{base_url}{path}"
    t0 = time.time()
    try:
        r = requests.request(method, url, params=params, timeout=timeout)
        elapsed = time.time() - t0
        try:
            body = r.json()
        except ValueError:
            body = {"_raw_text": r.text[:1000]}
        return {
            "status": r.status_code,
            "elapsed_ms": round(elapsed * 1000, 1),
            "body": mask(body),
        }
    except requests.RequestException as e:
        return {
            "status": "error",
            "elapsed_ms": round((time.time() - t0) * 1000, 1),
            "body": {"_error": str(e)[:500]},
        }


def fixture_path(name: str) -> Path:
    return FIXTURES / f"{name}.json"


def cmd_record(args):
    FIXTURES.mkdir(parents=True, exist_ok=True)
    cases = expand()
    print(f"Recording {len(cases)} fixtures against {args.base_url}")

    ok = fail = skip = 0
    for method, path, params, name in cases:
        result = fetch(args.base_url, method, path, params)
        status = result["status"]

        if isinstance(status, int) and 500 <= status < 600 and not args.include_errors:
            skip += 1
            print(f"  [SKIP {status}] {name}")
            continue

        path_obj = fixture_path(name)
        with open(path_obj, "w", encoding="utf-8") as f:
            json.dump({
                "request": {"method": method, "path": path, "params": params},
                "response": result,
            }, f, indent=2, ensure_ascii=False, sort_keys=True)
        ok += 1
        elapsed = result["elapsed_ms"]
        print(f"  [OK  {status}] {name}  ({elapsed}ms)")

    print(f"\nRecorded {ok}, skipped {skip}, failed {fail}")


def cmd_verify(args):
    cases = expand()
    print(f"Verifying {len(cases)} fixtures against {args.base_url}")

    matched = mismatched = missing = 0
    diffs: list[dict] = []

    for method, path, params, name in cases:
        path_obj = fixture_path(name)
        if not path_obj.exists():
            missing += 1
            print(f"  [MISSING] {name}")
            continue

        with open(path_obj, encoding="utf-8") as f:
            golden = json.load(f)["response"]

        actual = fetch(args.base_url, method, path, params)

        # Compare structurally — sort_keys to ignore ordering, mask handles volatiles
        g_norm = json.dumps(golden, sort_keys=True, ensure_ascii=False)
        a_norm = json.dumps(actual, sort_keys=True, ensure_ascii=False)

        if g_norm == a_norm:
            matched += 1
            if args.verbose:
                print(f"  [OK ] {name}")
        else:
            mismatched += 1
            diffs.append({"name": name, "golden_status": golden["status"], "actual_status": actual["status"]})
            print(f"  [DIFF] {name}  (golden={golden['status']}, actual={actual['status']})")
            if args.show_diff:
                _print_diff(golden, actual, indent=4)

    print(f"\nMatched: {matched}, Mismatched: {mismatched}, Missing: {missing}")
    if mismatched:
        sys.exit(1)


def _print_diff(golden: dict, actual: dict, indent: int = 0):
    """Show a brief diff (top-level keys only, truncated values)."""
    pad = " " * indent
    g_body = golden.get("body", {})
    a_body = actual.get("body", {})
    if not isinstance(g_body, dict) or not isinstance(a_body, dict):
        print(f"{pad}body type changed: {type(g_body).__name__} -> {type(a_body).__name__}")
        return
    g_keys = set(g_body.keys())
    a_keys = set(a_body.keys())
    if g_keys - a_keys:
        print(f"{pad}missing keys: {sorted(g_keys - a_keys)[:5]}")
    if a_keys - g_keys:
        print(f"{pad}new keys: {sorted(a_keys - g_keys)[:5]}")
    for k in sorted(g_keys & a_keys):
        if g_body[k] != a_body[k]:
            gv = json.dumps(g_body[k], ensure_ascii=False)[:100]
            av = json.dumps(a_body[k], ensure_ascii=False)[:100]
            print(f"{pad}{k}:  {gv}  →  {av}")


def main():
    parser = argparse.ArgumentParser(description="Golden-snapshot harness for FastAPI")
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="Backend URL (default: %(default)s)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record", help="Capture fresh fixtures")
    p_rec.add_argument("--include-errors", action="store_true", help="Include 5xx responses")

    p_ver = sub.add_parser("verify", help="Compare current responses to fixtures")
    p_ver.add_argument("-v", "--verbose", action="store_true")
    p_ver.add_argument("--show-diff", action="store_true", help="Print per-key diff on mismatch")

    args = parser.parse_args()
    if args.cmd == "record":
        cmd_record(args)
    elif args.cmd == "verify":
        cmd_verify(args)


if __name__ == "__main__":
    main()
