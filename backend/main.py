"""
Controlled Drug (CD) Register - Backend API  (PostgreSQL)
Run:  uvicorn main:app --reload --port 8000
"""
import csv
import io
import os
from datetime import date, datetime

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel

# Database connection: Vercel pe DATABASE_URL env variable, locally built-in DSN
DSN = os.environ.get(
    "DATABASE_URL",
    "host=localhost port=5432 dbname=cd_register user=postgres password=tehami2917",
).replace("channel_binding=require", "channel_binding=disable")

app = FastAPI(title="Controlled Drug Register API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Transaction types and their stock direction (+ incoming / - outgoing)
SIGN = {
    "Received": 1,
    "Transferred In": 1,
    "Adjustment (+)": 1,
    "Supplied": -1,
    "Destroyed": -1,
    "Returned to Supplier": -1,
    "Transferred Out": -1,
    "Adjustment (-)": -1,
}

COLS = [
    "date", "item_name", "strength", "form", "schedule", "txn_type", "qty", "unit",
    "signed", "balance", "patient", "prescriber", "prescriber_no", "rx_no", "rx_date",
    "max_days", "supplier", "invoice", "batch", "expiry", "person", "checked_by",
    "method", "witness", "certificate", "notes",
]


# ---------------------------------------------------------------- database
def db():
    return psycopg.connect(DSN)


def q(sql, args=(), one=False):
    """Run a query, return dict(s). '?' placeholders are converted to '%s'."""
    with db() as c, c.cursor(row_factory=dict_row) as cur:
        cur.execute(sql.replace("?", "%s"), args)
        rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def insert_entry(e):
    """Insert one register line and keep a running stock balance."""
    signed = SIGN[e["txn_type"]] * float(e.get("qty") or 0)
    with db() as c, c.cursor(row_factory=dict_row) as cur:
        prev = cur.execute(
            "SELECT COALESCE(SUM(signed),0) s FROM entries "
            "WHERE item_name=%s AND strength=%s AND form=%s",
            (e["item_name"], e.get("strength", ""), e.get("form", "")),
        ).fetchone()["s"]
        balance = prev + signed
        values = [signed if k == "signed" else balance if k == "balance" else e.get(k, "")
                  for k in COLS]
        cur.execute(
            f"INSERT INTO entries ({','.join(COLS)}) VALUES ({','.join(['%s'] * len(COLS))})",
            values,
        )
        cur.execute(
            'INSERT INTO audit (at, "user", action, detail) VALUES (%s,%s,%s,%s)',
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), e.get("person", ""),
             e["txn_type"], f'{e["item_name"]} {e.get("strength","")} x {e.get("qty","")} {e.get("unit","")}'),
        )
    return balance


def init():
    with db() as c, c.cursor(row_factory=dict_row) as cur:
        cur.execute(f"CREATE TABLE IF NOT EXISTS entries ("
                    f"id SERIAL PRIMARY KEY, {','.join(f'{k} TEXT' if k not in ('qty','signed','balance') else f'{k} DOUBLE PRECISION' for k in COLS)})")
        cur.execute("CREATE TABLE IF NOT EXISTS audit (id SERIAL PRIMARY KEY, "
                    'at TEXT, "user" TEXT, action TEXT, detail TEXT)')
        if cur.execute("SELECT COUNT(*) n FROM entries").fetchone()["n"] == 0:
            seed(cur)
        c.commit()


def seed(cur):
    """Demo data so the register is ready to show."""
    rows = [
        dict(date="2026-12-01", item_name="Morphine Sulphate", strength="10mg", form="Tablet", schedule="CD 2",
             txn_type="Received", qty=100, unit="tablet", supplier="Alliance Pharma", invoice="INV-4471",
             batch="MP2210", expiry="2027-08-31", person="Kamran Ahmed", checked_by="Dr. Sana", notes=""),
        dict(date="2026-12-02", item_name="Morphine Sulphate", strength="10mg", form="Tablet", schedule="CD 2",
             txn_type="Supplied", qty=30, unit="tablet", patient="Ali Raza", prescriber="Dr. Imran Khan",
             prescriber_no="PMC-11223", rx_no="RX-1001", rx_date="2026-12-02", max_days="30",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="28-day supply rule checked"),
        dict(date="2026-12-01", item_name="Diazepam", strength="5mg", form="Tablet", schedule="CD 4",
             txn_type="Received", qty=200, unit="tablet", supplier="Getz Pharma", invoice="INV-4480",
             batch="DZ5501", expiry="2027-01-15", person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-03", item_name="Diazepam", strength="5mg", form="Tablet", schedule="CD 4",
             txn_type="Supplied", qty=56, unit="tablet", patient="Fatima Noor", prescriber="Dr. Imran Khan",
             prescriber_no="PMC-11223", rx_no="RX-1002", rx_date="2026-12-03", max_days="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-02", item_name="Tramadol", strength="50mg", form="Capsule", schedule="CD 3",
             txn_type="Received", qty=100, unit="capsule", supplier="Searle", invoice="INV-4491",
             batch="TR8812", expiry="2027-05-31", person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-04", item_name="Tramadol", strength="50mg", form="Capsule", schedule="CD 3",
             txn_type="Supplied", qty=60, unit="capsule", patient="Bilal Hussain", prescriber="Dr. Ayesha",
             prescriber_no="PMC-44556", rx_no="RX-1003", rx_date="2026-12-04", max_days="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-05", item_name="Tramadol", strength="50mg", form="Capsule", schedule="CD 3",
             txn_type="Destroyed", qty=10, unit="capsule", method="Incineration", witness="Dr. Sana",
             certificate="DEC-2026-07", person="Kamran Ahmed", checked_by="Dr. Sana",
             notes="Expired stock destroyed on site"),
        dict(date="2026-12-06", item_name="Tramadol", strength="50mg", form="Capsule", schedule="CD 3",
             txn_type="Supplied", qty=25, unit="capsule", patient="Sara Iqbal", prescriber="Dr. Ayesha",
             prescriber_no="PMC-44556", rx_no="RX-1004", rx_date="2026-12-06", max_days="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-03", item_name="Oxycodone Solution", strength="5mg/5ml", form="Oral Solution",
             schedule="CD 2", txn_type="Received", qty=60, unit="ml", supplier="Merck", invoice="INV-4502",
             batch="OX3390", expiry="2026-12-31", person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-07", item_name="Oxycodone Solution", strength="5mg/5ml", form="Oral Solution",
             schedule="CD 2", txn_type="Supplied", qty=20, unit="ml", patient="Usman Tariq", prescriber="Dr. Imran Khan",
             prescriber_no="PMC-11223", rx_no="RX-1005", rx_date="2026-12-07", max_days="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-08", item_name="Morphine Sulphate", strength="10mg", form="Tablet", schedule="CD 2",
             txn_type="Adjustment (-)", qty=2, unit="tablet", person="Kamran Ahmed", checked_by="Dr. Sana",
             notes="2 tablets damaged (water spill) - counted by two staff"),
    ]
    for e in rows:
        signed = SIGN[e["txn_type"]] * float(e["qty"])
        prev = cur.execute(
            "SELECT COALESCE(SUM(signed),0) s FROM entries WHERE item_name=%s AND strength=%s AND form=%s",
            (e["item_name"], e["strength"], e["form"]),
        ).fetchone()["s"]
        values = [signed if k == "signed" else prev + signed if k == "balance" else e.get(k, "")
                  for k in COLS]
        cur.execute(f"INSERT INTO entries ({','.join(COLS)}) VALUES ({','.join(['%s'] * len(COLS))})", values)
    cur.execute('INSERT INTO audit (at, "user", action, detail) VALUES (%s,%s,%s,%s)',
                (date.today().isoformat() + " 09:00:00", "System", "Seed", "Demo register data created"))


# ---------------------------------------------------------------- API
class EntryIn(BaseModel):
    date: str = ""
    item_name: str = ""
    strength: str = ""
    form: str = ""
    schedule: str = ""
    txn_type: str = "Supplied"
    qty: float = 0
    unit: str = "tablet"
    patient: str = ""
    prescriber: str = ""
    prescriber_no: str = ""
    rx_no: str = ""
    rx_date: str = ""
    max_days: str = "30"
    supplier: str = ""
    invoice: str = ""
    batch: str = ""
    expiry: str = ""
    person: str = ""
    checked_by: str = ""
    method: str = ""
    witness: str = ""
    certificate: str = ""
    notes: str = ""


@app.get("/api/entries")
def list_entries():
    return q("SELECT * FROM entries ORDER BY id DESC")


@app.post("/api/entries")
def add_entry(e: EntryIn):
    data = e.dict()
    if not data["item_name"].strip():
        raise HTTPException(400, "Item name is required")
    if data["txn_type"] not in SIGN:
        raise HTTPException(400, "Invalid transaction type")
    if data["qty"] <= 0:
        raise HTTPException(400, "Quantity must be greater than 0")
    if data["txn_type"] == "Supplied" and not (data["patient"] and data["prescriber"] and data["rx_no"]):
        raise HTTPException(400, "Supply needs patient, prescriber and prescription number")
    if data["txn_type"] == "Destroyed" and not data["witness"]:
        raise HTTPException(400, "Destruction needs a witness name")
    if not data["person"].strip():
        raise HTTPException(400, "Recorded-by name is required")
    data["date"] = data["date"] or date.today().isoformat()
    balance = insert_entry(data)
    return {"ok": True, "balance": balance}


@app.get("/api/items")
def stock_on_hand():
    """Current balance of every distinct CD item."""
    rows = q("""
        SELECT item_name, strength, form, schedule, unit,
               SUM(signed) AS balance,
               MAX(expiry) AS expiry,
               MAX(date)    AS last_move
        FROM entries
        GROUP BY item_name, strength, form, schedule, unit
        ORDER BY item_name
    """)
    today = date.today()
    for r in rows:
        r["expiry_days"] = None
        r["status"] = "OK"
        if r["expiry"]:
            try:
                days = (date.fromisoformat(r["expiry"]) - today).days
                r["expiry_days"] = days
                if days <= 60:
                    r["status"] = "EXPIRING"
            except ValueError:
                pass
        if r["balance"] <= 10:
            r["status"] = "LOW STOCK"
    return rows


@app.get("/api/destructions")
def destructions():
    return q("SELECT * FROM entries WHERE txn_type='Destroyed' ORDER BY date DESC, id DESC")


@app.get("/api/audit")
def audit_log():
    return q('SELECT * FROM audit ORDER BY id DESC LIMIT 300')


@app.get("/api/summary")
def summary():
    today = date.today().isoformat()
    items = q("SELECT item_name, strength, form, schedule, unit, SUM(signed) balance, MAX(expiry) expiry "
              "FROM entries GROUP BY item_name, strength, form, schedule, unit")
    alerts = []
    for r in items:
        if r["balance"] <= 10:
            alerts.append({"level": "danger", "text": f'Low stock: {r["item_name"]} {r["strength"]} = {r["balance"]} {r["unit"]}'})
        elif r["expiry"]:
            days = (date.fromisoformat(r["expiry"]) - date.today()).days
            if days <= 60:
                alerts.append({"level": "warn", "text": f'Expires in {days} days: {r["item_name"]} {r["strength"]} ({r["expiry"]})'})
    return {
        "total_entries": q("SELECT COUNT(*) n FROM entries", one=True)["n"],
        "items_tracked": len(items),
        "supplied_today": q("SELECT COALESCE(SUM(qty),0) n FROM entries WHERE txn_type='Supplied' AND date=?",
                            (today,), one=True)["n"],
        "destroyed_total": q("SELECT COALESCE(SUM(qty),0) n FROM entries WHERE txn_type='Destroyed'", one=True)["n"],
        "alerts": alerts,
        "recent": q("SELECT * FROM entries ORDER BY id DESC LIMIT 6"),
    }


@app.get("/api/export")
def export_csv(view: str = "entries"):
    """Download register data as CSV (for Excel / archive)."""
    if view == "items":
        rows = q("SELECT item_name, strength, form, schedule, unit, SUM(signed) balance, MAX(expiry) expiry "
                 "FROM entries GROUP BY item_name, strength, form, schedule, unit")
    elif view == "destructions":
        rows = q("SELECT date, item_name, strength, qty, unit, method, witness, certificate, person, notes "
                 "FROM entries WHERE txn_type='Destroyed' ORDER BY date")
    else:
        rows = q("SELECT * FROM entries ORDER BY id")
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=cd_register_{view}.csv"},
    )


init()
