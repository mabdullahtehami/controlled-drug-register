"""API endpoints: register CRUD, catalog, dashboard, audit, CSV export."""
import csv
import io
from datetime import date

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel

from db import INSERT_COLS, SEARCH_EXPR, _date, _val, pool, q
from schema import SIGN

VERSION = "3.0"
router = APIRouter()


# ------------------------------------------------------------------- API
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


def insert_entry(e: dict) -> float:
    """Insert one register line.

    signed + running balance are computed by the database (trigger), so
    this is one atomic statement: no read-modify-write, no SUM() over the
    table, no lost update when two people save at the same time.
    """
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        values = [_val(k, e.get(k)) for k in INSERT_COLS]
        row = cur.execute(
            f"INSERT INTO entries ({', '.join(INSERT_COLS)}) "
            f"VALUES ({', '.join(['%s'] * len(INSERT_COLS))}) "
            f"RETURNING balance",
            values,
        ).fetchone()
        cur.execute(
            'INSERT INTO audit ("user", action, detail) VALUES (%s, %s, %s)',
            (e.get("person", ""), e["txn_type"],
             f'{e["item_name"]} {e.get("strength", "")} x {e.get("qty", "")} {e.get("unit", "")}'),
        )
    return float(row["balance"])


@router.get("/api/entries")
def list_entries(
    search: str = "",
    txn_type: str = "",
    schedule: str = "",
    from_date: str = "",
    to_date: str = "",
    item_name: str = "",
    strength: str = "",
    form: str = "",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """OPTIMISATION #7: filtered + paginated register view.

    v2 sent the ENTIRE table to the browser and filtered it with
    JavaScript (JSON.stringify ... .includes). Here the database does
    the filtering (with indexes) and only one page crosses the wire.
    """
    where, args = [], []

    if search.strip():
        # trigram index (idx_entries_search) makes ILIKE '%…%' fast
        where.append(f"({SEARCH_EXPR}) ILIKE %s")
        args.append(f"%{search.strip()}%")
    if txn_type:
        where.append("txn_type = %s")
        args.append(txn_type)
    if schedule:
        where.append("schedule = %s")
        args.append(schedule)
    if from_date:
        where.append("date >= %s")
        args.append(_date(from_date, "from_date"))
    if to_date:
        where.append("date <= %s")
        args.append(_date(to_date, "to_date"))
    if item_name:
        where.append("item_name = %s")
        args.append(item_name)
    if strength:
        where.append("strength = %s")
        args.append(strength)
    if form:
        where.append("form = %s")
        args.append(form)

    cond = (" WHERE " + " AND ".join(where)) if where else ""

    # one round-trip: rows + total (window count runs before LIMIT)
    rows = q(
        f"SELECT *, COUNT(*) OVER () AS total FROM entries{cond} "
        f"ORDER BY id DESC LIMIT %s OFFSET %s",
        (*args, limit, offset),
    )
    if rows:
        total = rows[0].pop("total")
        for r in rows[1:]:
            r.pop("total", None)
    else:
        # page is past the end (or nothing matched) -> count for real
        total = q(f"SELECT COUNT(*) AS n FROM entries{cond}", args, one=True)["n"]
    return {"items": rows, "total": total}


@router.post("/api/entries")
def add_entry(e: EntryIn):
    data = e.model_dump()
    if not data["item_name"].strip():
        raise HTTPException(400, "Drug name is required")
    if data["txn_type"] not in SIGN:
        raise HTTPException(400, "Invalid transaction type")
    if data["schedule"] not in ("CII", "CIII", "CIV", "CV", ""):
        raise HTTPException(400, "Invalid DEA schedule")
    if not data["qty"] > 0:          # also catches NaN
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
    for field in ("date", "rx_date", "expiry"):
        if data[field]:
            _date(data[field], field)   # 400 instead of a database error
    data["date"] = data["date"] or date.today().isoformat()
    balance = insert_entry(data)
    return {"ok": True, "balance": balance}


@router.get("/api/items")
def drug_catalog():
    """Product catalog: one row per drug.

    balance comes straight from `stock` (primary-key rows); the entry
    aggregates use the covering index idx_entries_product. OPTIMISATION
    note: expiry is MIN(expiry) - the EARLIEST batch - so a batch that
    expires tomorrow is never hidden behind a later batch (v2 used MAX,
    which could miss an expiring batch).
    """
    rows = q("""
        SELECT s.item_name, s.strength, s.form, s.schedule, s.ndc, s.unit,
               s.balance,
               COALESCE(e.qty_in, 0)    AS qty_in,
               COALESCE(e.qty_out, 0)   AS qty_out,
               COALESCE(e.supplied, 0)  AS supplied,
               COALESCE(e.destroyed, 0) AS destroyed,
               COALESCE(e.entries, 0)   AS entries,
               e.expiry,
               e.last_move
        FROM stock s
        LEFT JOIN (
            SELECT item_name, strength, form,
                   SUM(qty) FILTER (WHERE signed > 0)           AS qty_in,
                   SUM(qty) FILTER (WHERE signed < 0)            AS qty_out,
                   SUM(qty) FILTER (WHERE txn_type = 'Supplied')  AS supplied,
                   SUM(qty) FILTER (WHERE txn_type = 'Destroyed') AS destroyed,
                   COUNT(*)    AS entries,
                   MIN(expiry) AS expiry,
                   MAX(date)   AS last_move
            FROM entries
            GROUP BY item_name, strength, form
        ) e USING (item_name, strength, form)
        ORDER BY s.item_name
    """)
    today = date.today()
    for r in rows:
        r["expiry_days"] = None
        r["status"] = "OK"
        if r["expiry"]:
            days = (r["expiry"] - today).days
            r["expiry_days"] = days
            if days <= 60:
                r["status"] = "EXPIRING"
        if r["balance"] <= 10:
            r["status"] = "LOW STOCK"
    return rows


@router.get("/api/destructions")
def destructions():
    # idx_entries_type_date turns this into an index scan
    return q("SELECT * FROM entries WHERE txn_type = 'Destroyed' "
             "ORDER BY date DESC, id DESC")


@router.get("/api/audit")
def audit_log():
    return q("""SELECT id, to_char(at, 'YYYY-MM-DD HH24:MI:SS') AS at,
                       "user", action, detail
                FROM audit ORDER BY id DESC LIMIT 300""")


@router.get("/health")
def health():
    """Liveness check for monitors / load balancers."""
    q("SELECT 1")
    return {"ok": True, "version": VERSION}


# OPTIMISATION #8: the whole dashboard in ONE query.
# v2 ran five separate queries, each with its own connection + round-trip.
SUMMARY_SQL = """
    SELECT
        (SELECT COUNT(*) FROM entries) AS total_entries,
        (SELECT COUNT(*) FROM stock)   AS items_tracked,
        (SELECT COALESCE(SUM(qty), 0) FROM entries
          WHERE txn_type = 'Supplied' AND date = CURRENT_DATE) AS supplied_today,
        (SELECT COALESCE(SUM(qty), 0) FROM entries
          WHERE txn_type = 'Destroyed') AS destroyed_total,
        (SELECT json_agg(x) FROM (
            SELECT * FROM entries ORDER BY id DESC LIMIT 6
         ) x) AS recent,
        (SELECT json_agg(json_build_object(
                     'item_name', s.item_name, 'strength', s.strength,
                     'unit', s.unit, 'balance', s.balance, 'expiry', e.expiry)
                 ORDER BY s.item_name)
            FROM stock s
            LEFT JOIN (SELECT item_name, strength, form, MIN(expiry) AS expiry
                       FROM entries GROUP BY item_name, strength, form) e
              USING (item_name, strength, form)
           WHERE s.balance <= 10
              OR (e.expiry IS NOT NULL
                  AND e.expiry <= CURRENT_DATE + 60)) AS alert_items
"""


@router.get("/api/summary")
def summary():
    r = q(SUMMARY_SQL, one=True)
    alerts = []
    for item in (r["alert_items"] or []):
        if item["balance"] <= 10:
            alerts.append({"level": "danger",
                           "text": f'Low stock: {item["item_name"]} {item["strength"]} '
                                   f'= {item["balance"]} {item["unit"]}'})
        elif item["expiry"]:
            days = (date.fromisoformat(item["expiry"]) - date.today()).days
            alerts.append({"level": "warn",
                           "text": f'Expires in {days} days: {item["item_name"]} '
                                   f'{item["strength"]} ({item["expiry"]})'})
    return {
        "total_entries": r["total_entries"],
        "items_tracked": r["items_tracked"],
        "supplied_today": r["supplied_today"],
        "destroyed_total": r["destroyed_total"],
        "alerts": alerts,
        "recent": r["recent"] or [],
    }


# OPTIMISATION #9: CSV export streams from a server-side cursor.
# v2 built the whole file in a StringIO (all rows in RAM); here rows
# arrive from the database in batches of 500 - constant memory.
EXPORTS = {
    "entries": "SELECT * FROM entries ORDER BY id",
    "items": """
        SELECT s.item_name, s.strength, s.form, s.schedule, s.ndc, s.unit,
               s.balance, g.expiry
        FROM stock s
        LEFT JOIN (SELECT item_name, strength, form, MIN(expiry) AS expiry
                   FROM entries GROUP BY item_name, strength, form) g
          USING (item_name, strength, form)
        ORDER BY s.item_name
    """,
    "destructions": ("SELECT date, item_name, strength, qty, unit, method, "
                     "witness, certificate, person, notes FROM entries "
                     "WHERE txn_type = 'Destroyed' ORDER BY date"),
}


@router.get("/api/export")
def export_csv(view: str = "entries"):
    """Download register data as CSV (for Excel / archive)."""
    if view not in EXPORTS:
        raise HTTPException(400, "Unknown export view")
    sql = EXPORTS[view]

    def generate():
        with pool.connection() as conn, conn.cursor(name="csv_export") as cur:
            cur.itersize = 500          # rows fetched per round-trip
            cur.execute(sql)
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow([d.name for d in cur.description])
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
            for row in cur:
                writer.writerow(["" if v is None else v for v in row])
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)

    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=cd_register_{view}.csv"},
    )
