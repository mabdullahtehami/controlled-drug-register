"""End-to-end API test for the optimised CD register backend."""
import json
import urllib.error
import urllib.request
import urllib.parse

BASE = "http://127.0.0.1:8000/api"


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def post(path, body):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS  {name}")
    else:
        fail += 1
        print(f"  FAIL  {name}  {detail}")


# 1. summary (single CTE query)
st, body = get("/summary")
s = json.loads(body)
check("summary status 200", st == 200)
check("summary total_entries=33", s["total_entries"] == 33, s.get("total_entries"))
check("summary items_tracked=14", s["items_tracked"] == 14, s.get("items_tracked"))
check("summary has alerts list", isinstance(s["alerts"], list), type(s["alerts"]))
check("summary recent=6 rows", len(s["recent"]) == 6, len(s["recent"]))
print(f"        alerts: {[a['text'] for a in s['alerts']][:4]}")

# 2. entries pagination
st, body = get("/entries?limit=10")
d = json.loads(body)
check("entries page status 200", st == 200)
check("entries page has 10 items", len(d["items"]) == 10, len(d["items"]))
check("entries total=33", d["total"] == 33, d["total"])
check("entries sorted newest first", d["items"][0]["id"] > d["items"][-1]["id"])

st, body = get("/entries?limit=10&offset=30")
d2 = json.loads(body)
check("offset page has 3 items", len(d2["items"]) == 3, len(d2["items"]))
check("offset total still 33", d2["total"] == 33)

# 3. server-side filters
st, body = get("/entries?txn_type=Destroyed")
d = json.loads(body)
check("filter txn_type=Destroyed", d["total"] == 2 and all(r["txn_type"] == "Destroyed" for r in d["items"]), d["total"])

st, body = get("/entries?schedule=CII")
d = json.loads(body)
check("filter schedule=CII", d["total"] > 0 and all(r["schedule"] == "CII" for r in d["items"]), d["total"])

st, body = get("/entries?from_date=2026-12-08&to_date=2026-12-13")
d = json.loads(body)
check("date range filter", d["total"] > 0 and all("2026-12-08" <= r["date"] <= "2026-12-13" for r in d["items"]), d["total"])

st, body = get("/entries?search=morphine")
d = json.loads(body)
check("trigram search 'morphine'", d["total"] >= 3, d["total"])

st, body = get("/entries?search=RX-1001")
d = json.loads(body)
check("search by Rx number", d["total"] == 1, d["total"])

st, body = get("/entries?search=" + urllib.parse.quote("Ali Raza"))
d = json.loads(body)
check("search by patient name", d["total"] == 1, d["total"])

st, body = get("/entries?item_name=" + urllib.parse.quote("Morphine Sulphate")
               + "&strength=10mg&form=Tablet")
d = json.loads(body)
check("product detail filter", d["total"] == 3, d["total"])

st, body = get("/entries?from_date=bad-date")
check("bad date -> 400", st == 400, st)

# 4. items catalog
st, body = get("/items")
items = json.loads(body)
check("items status 200", st == 200)
check("items count=14", len(items) == 14, len(items))
morph = next((i for i in items if i["item_name"] == "Morphine Sulphate"), None)
check("morphine found", morph is not None)
if morph:
    # 100 received - 30 supplied - 2 adjustment = 68
    check("morphine balance=68", morph["balance"] == 68, morph["balance"])
    check("morphine qty_in=100", morph["qty_in"] == 100, morph["qty_in"])
    check("morphine qty_out=32", morph["qty_out"] == 32, morph["qty_out"])
    check("morphine status OK", morph["status"] in ("OK", "EXPIRING", "LOW STOCK"), morph["status"])
    print(f"        morphine: balance={morph['balance']} in={morph['qty_in']} out={morph['qty_out']} "
          f"supplied={morph['supplied']} destroyed={morph['destroyed']} expiry={morph['expiry']}")

# 5. destructions / audit
st, body = get("/destructions")
dd = json.loads(body)
check("destructions count=2", len(dd) == 2, len(dd))

st, body = get("/audit")
aa = json.loads(body)
check("audit has rows", len(aa) >= 3, len(aa))
check("audit at format", all(" " in a["at"] and "T" not in a["at"] for a in aa[:3]), aa[0]["at"] if aa else None)

# 6. CSV export (streaming)
st, body = get("/export?view=entries")
lines = body.decode().strip().splitlines()
check("export entries header", lines[0].startswith("id,date,item_name"), lines[0][:40])
check("export rows = 33+header", len(lines) == 34, len(lines))
st, body = get("/export?view=items")
check("export items works", body.decode().count("\n") >= 14, body.decode()[:60])
st, body = get("/export?view=destructions")
check("export destructions works", body.decode().count("\n") == 3, body.decode().count("\n"))
st, body = get("/export?view=bogus")
check("unknown export -> 400", st == 400, st)

# 7. POST a new entry (trigger computes balance)
new = dict(date="2026-12-15", item_name="Morphine Sulphate", strength="10mg", form="Tablet",
           schedule="CII", ndc="00406-5121-01", txn_type="Supplied", qty=8, unit="tablet",
           patient="Test Patient", prescriber="Dr. Test", prescriber_dea="TT1234567",
           rx_no="RX-9999", rx_date="2026-12-15", days_supply="7",
           person="QA Tester", checked_by="Dr. Sana", notes="api test entry")
st, body = post("/entries", new)
r = json.loads(body)
check("POST entry ok", st == 200 and r.get("ok"), (st, body[:200]))
check("POST balance = 68-8 = 60", r.get("balance") == 60, r.get("balance"))

# invalid inputs must be rejected
st, body = post("/entries", {**new, "qty": -5})
check("negative qty -> 400", st == 400, st)
st, body = post("/entries", {**new, "txn_type": "Bogus"})
check("bad txn_type -> 400", st == 400, st)
st, body = post("/entries", {**new, "rx_no": ""})
check("supplied without Rx -> 400", st == 400, st)
st, body = post("/entries", {**new, "date": "15/12/2026"})
check("bad date -> 400", st == 400, st)

# verify the new entry landed with correct running balance
st, body = get("/entries?rx_no=&search=RX-9999")
d = json.loads(body)
check("new entry visible", d["total"] == 1, d["total"])
if d["items"]:
    check("new entry balance=60", d["items"][0]["balance"] == 60, d["items"][0]["balance"])

# 8. concurrency: two simultaneous inserts must not lose an update
import threading
results = []
def insert(qty, tag):
    e = {**new, "rx_no": f"RX-{tag}", "qty": qty, "notes": f"concurrent {tag}"}
    st, body = post("/entries", e)
    results.append(json.loads(body).get("balance"))
ts = [threading.Thread(target=insert, args=(5, i)) for i in (1, 2)]
[t.start() for t in ts]
[t.join() for t in ts]
st, body = get("/items")
items = json.loads(body)
morph = next(i for i in items if i["item_name"] == "Morphine Sulphate")
# 60 - 5 - 5 = 50 (both concurrent inserts must be reflected)
check("concurrent inserts: balance=50", morph["balance"] == 50, morph["balance"])
print(f"        concurrent balances: {results}")

# cleanup the QA rows so the demo data stays clean
import psycopg
with psycopg.connect("host=localhost port=5432 dbname=cd_register user=postgres password=tehami2917") as c:
    with c.cursor() as cur:
        cur.execute("DELETE FROM entries WHERE rx_no LIKE 'RX-9999' OR notes LIKE 'concurrent %'")
        cur.execute("DELETE FROM audit WHERE \"user\" = 'QA Tester'")
        # stock is now stale -> recompute (normally the trigger keeps it in sync;
        # rows are never deleted through the API, this is test cleanup only)
        cur.execute("""
            UPDATE stock s SET balance = COALESCE(e.b, 0)
            FROM (SELECT item_name, strength, form, SUM(signed) AS b
                  FROM entries GROUP BY item_name, strength, form) e
            WHERE s.item_name = e.item_name AND s.strength = e.strength AND s.form = e.form
        """)
        cur.execute("""
            DELETE FROM stock s WHERE NOT EXISTS (
                SELECT 1 FROM entries e WHERE e.item_name = s.item_name
                    AND e.strength = s.strength AND e.form = s.form)
        """)
        c.commit()
    print("\n[test rows cleaned up]")

st, body = get("/summary")
s = json.loads(body)
check("after cleanup total=33", s["total_entries"] == 33, s["total_entries"])

print(f"\n==== {ok} passed, {fail} failed ====")
raise SystemExit(1 if fail else 0)
