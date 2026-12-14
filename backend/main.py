"""
Controlled Drug (CD) Register - USA style backend (PostgreSQL)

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

DSN = os.environ.get(
    "DATABASE_URL",
    "host=localhost port=5432 dbname=cd_register user=postgres password=tehami2917",
).replace("channel_binding=require", "channel_binding=disable")

app = FastAPI(title="Controlled Drug Register API", version="2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# transaction type -> stock direction (+ incoming / - outgoing)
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
    "date", "item_name", "strength", "form", "schedule", "ndc", "txn_type",
    "qty", "unit", "signed", "balance", "patient", "prescriber", "prescriber_dea",
    "rx_no", "rx_date", "days_supply", "supplier", "invoice", "batch", "expiry",
    "person", "checked_by", "method", "witness", "certificate", "notes",
]
NUM = ("qty", "signed", "balance")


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
        # old (v1) schema -> rebuild with fresh USA-style demo data
        cur.execute("SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='entries'")
        old = {r["column_name"] for r in cur.fetchall()}
        if old and "ndc" not in old:
            cur.execute("DROP TABLE entries, audit CASCADE")
        cur.execute(f"CREATE TABLE IF NOT EXISTS entries ("
                    f"id SERIAL PRIMARY KEY, {','.join(f'{k} TEXT' if k not in NUM else f'{k} DOUBLE PRECISION' for k in COLS)})")
        cur.execute("CREATE TABLE IF NOT EXISTS audit (id SERIAL PRIMARY KEY, "
                    'at TEXT, "user" TEXT, action TEXT, detail TEXT)')
        if cur.execute("SELECT COUNT(*) n FROM entries").fetchone()["n"] == 0:
            seed(cur)
        c.commit()


def seed(cur):
    """Demo data so the register opens with content to show."""
    rows = [
        dict(date="2026-12-01", item_name="Morphine Sulphate", strength="10mg", form="Tablet",
             schedule="CII", ndc="00406-5121-01", txn_type="Received", qty=100, unit="tablet",
             supplier="Cardinal Health", invoice="INV-4471", batch="MP2210", expiry="2027-08-31",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-02", item_name="Morphine Sulphate", strength="10mg", form="Tablet",
             schedule="CII", ndc="00406-5121-01", txn_type="Supplied", qty=30, unit="tablet",
             patient="Ali Raza", prescriber="Dr. Imran Khan", prescriber_dea="KI2345671",
             rx_no="RX-1001", rx_date="2026-12-02", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="CII - no refills permitted"),
        dict(date="2026-12-01", item_name="Diazepam", strength="5mg", form="Tablet",
             schedule="CIV", ndc="00140-0055-01", txn_type="Received", qty=200, unit="tablet",
             supplier="McKesson", invoice="INV-4480", batch="DZ5501", expiry="2027-01-15",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-03", item_name="Diazepam", strength="5mg", form="Tablet",
             schedule="CIV", ndc="00140-0055-01", txn_type="Supplied", qty=56, unit="tablet",
             patient="Fatima Noor", prescriber="Dr. Imran Khan", prescriber_dea="KI2345671",
             rx_no="RX-1002", rx_date="2026-12-03", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-02", item_name="Tramadol", strength="50mg", form="Capsule",
             schedule="CIII", ndc="00093-0058-01", txn_type="Received", qty=100, unit="capsule",
             supplier="Amneal Pharma", invoice="INV-4491", batch="TR8812", expiry="2027-05-31",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-04", item_name="Tramadol", strength="50mg", form="Capsule",
             schedule="CIII", ndc="00093-0058-01", txn_type="Supplied", qty=60, unit="capsule",
             patient="Bilal Hussain", prescriber="Dr. Ayesha Siddiqui", prescriber_dea="SA4455672",
             rx_no="RX-1003", rx_date="2026-12-04", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-05", item_name="Tramadol", strength="50mg", form="Capsule",
             schedule="CIII", ndc="00093-0058-01", txn_type="Destroyed", qty=10, unit="capsule",
             method="Incineration", witness="Dr. Sana", certificate="DEC-2026-07",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="Expired stock destroyed on site"),
        dict(date="2026-12-06", item_name="Tramadol", strength="50mg", form="Capsule",
             schedule="CIII", ndc="00093-0058-01", txn_type="Supplied", qty=25, unit="capsule",
             patient="Sara Iqbal", prescriber="Dr. Ayesha Siddiqui", prescriber_dea="SA4455672",
             rx_no="RX-1004", rx_date="2026-12-06", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-03", item_name="Oxycodone Solution", strength="5mg/5ml", form="Oral Solution",
             schedule="CII", ndc="00406-8322-16", txn_type="Received", qty=60, unit="ml",
             supplier="Merck", invoice="INV-4502", batch="OX3390", expiry="2026-12-31",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-07", item_name="Oxycodone Solution", strength="5mg/5ml", form="Oral Solution",
             schedule="CII", ndc="00406-8322-16", txn_type="Supplied", qty=20, unit="ml",
             patient="Usman Tariq", prescriber="Dr. Imran Khan", prescriber_dea="KI2345671",
             rx_no="RX-1005", rx_date="2026-12-07", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-08", item_name="Morphine Sulphate", strength="10mg", form="Tablet",
             schedule="CII", ndc="00406-5121-01", txn_type="Adjustment (-)", qty=2, unit="tablet",
             person="Kamran Ahmed", checked_by="Dr. Sana",
             notes="2 tablets damaged (water spill) - counted by two staff"),
        dict(date="2026-12-01", item_name="Fentanyl Transdermal", strength="25mcg/hr", form="Patch",
             schedule="CII", ndc="00288-0184-01", txn_type="Received", qty=5, unit="patch",
             supplier="McKesson", invoice="INV-4510", batch="FP2601", expiry="2028-02-29",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-05", item_name="Fentanyl Transdermal", strength="25mcg/hr", form="Patch",
             schedule="CII", ndc="00288-0184-01", txn_type="Supplied", qty=2, unit="patch",
             patient="Nadia Shah", prescriber="Dr. Faisal Mehmood", prescriber_dea="MF5566778",
             rx_no="RX-1006", rx_date="2026-12-05", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana", notes="CII patch - dispensed in original packaging"),
        dict(date="2026-12-01", item_name="Hydrocodone/APAP", strength="5-325mg", form="Tablet",
             schedule="CII", ndc="00406-0552-01", txn_type="Received", qty=120, unit="tablet",
             supplier="Cardinal Health", invoice="INV-4515", batch="HC6602", expiry="2027-11-30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-06", item_name="Hydrocodone/APAP", strength="5-325mg", form="Tablet",
             schedule="CII", ndc="00406-0552-01", txn_type="Supplied", qty=40, unit="tablet",
             patient="Rafi Ullah", prescriber="Dr. Imran Khan", prescriber_dea="KI2345671",
             rx_no="RX-1007", rx_date="2026-12-06", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-02", item_name="Alprazolam", strength="0.5mg", form="Tablet",
             schedule="CIV", ndc="00093-7164-01", txn_type="Received", qty=180, unit="tablet",
             supplier="McKesson", invoice="INV-4519", batch="AZ7710", expiry="2027-09-30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-07", item_name="Alprazolam", strength="0.5mg", form="Tablet",
             schedule="CIV", ndc="00093-7164-01", txn_type="Supplied", qty=60, unit="tablet",
             patient="Zara Malik", prescriber="Dr. Ayesha Siddiqui", prescriber_dea="SA4455672",
             rx_no="RX-1008", rx_date="2026-12-07", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-12", item_name="Alprazolam", strength="0.5mg", form="Tablet",
             schedule="CIV", ndc="00093-7164-01", txn_type="Destroyed", qty=8, unit="tablet",
             method="Incineration", witness="Dr. Sana", certificate="DEC-2026-11",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="Damaged stock (torn blisters)"),
        dict(date="2026-12-02", item_name="Lorazepam", strength="2mg", form="Tablet",
             schedule="CIV", ndc="00186-0962-01", txn_type="Received", qty=90, unit="tablet",
             supplier="Amneal Pharma", invoice="INV-4523", batch="LZ8821", expiry="2026-12-20",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-08", item_name="Lorazepam", strength="2mg", form="Tablet",
             schedule="CIV", ndc="00186-0962-01", txn_type="Supplied", qty=20, unit="tablet",
             patient="Kamran Shah", prescriber="Dr. Faisal Mehmood", prescriber_dea="MF5566778",
             rx_no="RX-1009", rx_date="2026-12-08", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-13", item_name="Lorazepam", strength="2mg", form="Tablet",
             schedule="CIV", ndc="00186-0962-01", txn_type="Returned to Supplier", qty=10, unit="tablet",
             supplier="Amneal Pharma", invoice="CN-4523",
             person="Hina Malik", checked_by="Dr. Sana", notes="Short-dated stock returned to supplier"),
        dict(date="2026-12-03", item_name="Codeine/APAP", strength="30-300mg", form="Tablet",
             schedule="CIII", ndc="00406-0121-01", txn_type="Received", qty=100, unit="tablet",
             supplier="Cardinal Health", invoice="INV-4527", batch="CD9931", expiry="2027-04-30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-09", item_name="Codeine/APAP", strength="30-300mg", form="Tablet",
             schedule="CIII", ndc="00406-0121-01", txn_type="Supplied", qty=30, unit="tablet",
             patient="Hassan Raza", prescriber="Dr. Imran Khan", prescriber_dea="KI2345671",
             rx_no="RX-1010", rx_date="2026-12-09", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-03", item_name="Methadone", strength="10mg", form="Tablet",
             schedule="CII", ndc="00406-0620-01", txn_type="Received", qty=60, unit="tablet",
             supplier="Merck", invoice="INV-4531", batch="MT1120", expiry="2027-06-30",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-10", item_name="Methadone", strength="10mg", form="Tablet",
             schedule="CII", ndc="00406-0620-01", txn_type="Supplied", qty=30, unit="tablet",
             patient="Sami Uddin", prescriber="Dr. Faisal Mehmood", prescriber_dea="MF5566778",
             rx_no="RX-1011", rx_date="2026-12-10", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="Observed dosing - witness present"),
        dict(date="2026-12-04", item_name="Amphetamine/Dextroamphetamine", strength="10mg", form="Tablet",
             schedule="CII", ndc="00555-0954-02", txn_type="Received", qty=60, unit="tablet",
             supplier="Teva Pharma", invoice="INV-4535", batch="AD4402", expiry="2027-12-31",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-11", item_name="Amphetamine/Dextroamphetamine", strength="10mg", form="Tablet",
             schedule="CII", ndc="00555-0954-02", txn_type="Supplied", qty=30, unit="tablet",
             patient="Ahmed Khan", prescriber="Dr. Ayesha Siddiqui", prescriber_dea="SA4455672",
             rx_no="RX-1012", rx_date="2026-12-11", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-04", item_name="Buprenorphine/Naloxone", strength="8-2mg", form="Film",
             schedule="CIII", ndc="12496-1208-01", txn_type="Received", qty=30, unit="film",
             supplier="McKesson", invoice="INV-4540", batch="BN5507", expiry="2027-03-31",
             person="Kamran Ahmed", checked_by="Dr. Sana"),
        dict(date="2026-12-12", item_name="Buprenorphine/Naloxone", strength="8-2mg", form="Film",
             schedule="CIII", ndc="12496-1208-01", txn_type="Supplied", qty=20, unit="film",
             patient="Tariq Mehmood", prescriber="Dr. Faisal Mehmood", prescriber_dea="MF5566778",
             rx_no="RX-1013", rx_date="2026-12-12", days_supply="30",
             person="Kamran Ahmed", checked_by="Dr. Sana", notes="OTP co-prescription verified"),
        dict(date="2026-12-05", item_name="Methylphenidate", strength="10mg", form="Tablet",
             schedule="CII", ndc="00078-0351-05", txn_type="Received", qty=90, unit="tablet",
             supplier="Sandoz", invoice="INV-4544", batch="MP6613", expiry="2027-10-31",
             person="Hina Malik", checked_by="Dr. Sana"),
        dict(date="2026-12-13", item_name="Methylphenidate", strength="10mg", form="Tablet",
             schedule="CII", ndc="00078-0351-05", txn_type="Supplied", qty=30, unit="tablet",
             patient="Laraib Noor", prescriber="Dr. Ayesha Siddiqui", prescriber_dea="SA4455672",
             rx_no="RX-1014", rx_date="2026-12-13", days_supply="30",
             person="Hina Malik", checked_by="Dr. Sana"),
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
    schedule: str = "CIII"
    ndc: str = ""
    txn_type: str = "Supplied"
    qty: float = 0
    unit: str = "tablet"
    patient: str = ""
    prescriber: str = ""
    prescriber_dea: str = ""
    rx_no: str = ""
    rx_date: str = ""
    days_supply: str = "30"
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
    data = e.model_dump()
    if not data["item_name"].strip():
        raise HTTPException(400, "Drug name is required")
    if data["txn_type"] not in SIGN:
        raise HTTPException(400, "Invalid transaction type")
    if data["qty"] <= 0:
        raise HTTPException(400, "Quantity must be greater than 0")
    if data["txn_type"] == "Supplied":
        for f, label in (("patient", "patient"), ("prescriber", "prescriber"),
                         ("prescriber_dea", "prescriber DEA number"), ("rx_no", "prescription number")):
            if not data[f].strip():
                raise HTTPException(400, f"Supply needs {label}")
    if data["txn_type"] == "Destroyed" and not data["witness"].strip():
        raise HTTPException(400, "Destruction needs a witness name")
    if not data["person"].strip():
        raise HTTPException(400, "Recorded-by name is required")
    data["date"] = data["date"] or date.today().isoformat()
    balance = insert_entry(data)
    return {"ok": True, "balance": balance}


@app.get("/api/items")
def drug_catalog():
    """Product catalog: every distinct controlled drug with stock statistics."""
    rows = q("""
        SELECT item_name, strength, form, schedule, ndc, unit,
               SUM(signed) AS balance,
               SUM(CASE WHEN signed > 0 THEN qty ELSE 0 END) AS qty_in,
               SUM(CASE WHEN signed < 0 THEN qty ELSE 0 END) AS qty_out,
               SUM(CASE WHEN txn_type='Supplied' THEN qty ELSE 0 END) AS supplied,
               SUM(CASE WHEN txn_type='Destroyed' THEN qty ELSE 0 END) AS destroyed,
               COUNT(*) AS entries,
               MAX(expiry) AS expiry,
               MAX(date)    AS last_move
        FROM entries
        GROUP BY item_name, strength, form, schedule, ndc, unit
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
        rows = q("SELECT item_name, strength, form, schedule, ndc, unit, SUM(signed) balance, MAX(expiry) expiry "
                 "FROM entries GROUP BY item_name, strength, form, schedule, ndc, unit")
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
