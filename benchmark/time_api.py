"""Time the API endpoints against a running server (before vs after).

Usage:
    python time_api.py "BEFORE (old v2 code, 100k rows)" http://127.0.0.1:8001
    python time_api.py "AFTER  (new v3 code, 100k rows)" http://127.0.0.1:8001
"""
import json
import sys
import time
import urllib.request

LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8001"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=180) as r:
        return r.read()


def post(path, body):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def timeit(name, fn, n=3):
    best, size = float("inf"), 0
    for _ in range(n):
        t0 = time.perf_counter()
        body = fn()
        best = min(best, (time.perf_counter() - t0) * 1000)
        size = len(body)
    print(f"  {name:44s} {best:9.1f} ms   ({size / 1024:>9,.0f} KB)")
    return best


entry = dict(
    date="2026-12-15", item_name="Morphine Sulphate", strength="10mg",
    form="Tablet", schedule="CII", ndc="00406-5121-01", txn_type="Supplied",
    qty=5, unit="tablet", patient="Bench Test", prescriber="Dr. Bench",
    prescriber_dea="BB1234567", rx_no="RX-BENCH", rx_date="2026-12-15",
    days_supply="30", person="Bench", checked_by="Dr. Sana", notes="timing test",
)

print(f"\n===== {LABEL} =====")
timeit("GET /entries (whole table - what v2 sent)", lambda: get("/api/entries"))
timeit("GET /entries?limit=100 (one page)", lambda: get("/api/entries?limit=100"))
timeit("GET /summary (dashboard)", lambda: get("/api/summary"))
timeit("GET /items (product catalog)", lambda: get("/api/items"))
timeit("POST /entries (new row)", lambda: post("/api/entries", entry), n=5)
