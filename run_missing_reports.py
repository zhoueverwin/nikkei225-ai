"""Run rapid rating agent for all companies missing a free report."""
import subprocess
import sys
import time
from pipeline.db import get_connection

conn = get_connection()
missing = conn.execute("""
    SELECT c.id, c.name FROM companies c
    WHERE NOT EXISTS (
        SELECT 1 FROM reports r
        WHERE r.company_id = c.id AND r.tier = 'free'
    )
    ORDER BY c.id
""").fetchall()
conn.close()

total = len(missing)
print(f"Generating reports for {total} companies...\n")

for i, (code, name) in enumerate(missing, 1):
    print(f"[{i}/{total}] {code} {name}")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "agents.cli", "rapid-rating", "--code", code],
            capture_output=True, text=True, timeout=120
        )
        if result.returncode == 0:
            print(f"  ✓ done")
        else:
            print(f"  ✗ error: {result.stderr[-200:]}")
    except subprocess.TimeoutExpired:
        print(f"  ✗ timeout")
    except Exception as e:
        print(f"  ✗ {e}")
    time.sleep(2)

conn = get_connection()
total_reports = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
print(f"\nDone. Total reports in DB: {total_reports}")
