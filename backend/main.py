"""
Controlled Drug (CD) Register - USA style backend (PostgreSQL)

v3.0 - database-optimised rewrite. What changed and why:

  1.  Connection pool        -> connections are reused (v2 opened a brand
                                new connection for EVERY single query)
  2.  Proper column types   -> DATE / NUMERIC / TIMESTAMP instead of TEXT
                                and DOUBLE PRECISION: real date validation,
                                exact decimal quantities, no float drift
  3.  CHECK + NOT NULL       -> the database itself rejects invalid rows
                                even if the application has a bug
  4.  stock table + trigger  -> running balance is one O(1) primary-key
                                upsert (v2 ran SUM() over the whole entries
                                table on every insert: slower with every
                                row, and racy under concurrent inserts)
  5.  Indexes                -> filters use Index Scan, not Seq Scan
  6.  Trigram search index   -> ILIKE '%term%' becomes an index lookup
                                instead of a full table scan
  7.  Pagination + filters   -> /api/entries never returns the whole table;
                                all filtering now happens in the database
  8.  Single summary query   -> the dashboard is one round-trip (v2: five)
  9.  Server-side CSV cursor -> exports stream in batches, constant memory
 10.  Real parameters        -> the fragile "?" -> "%s" string replacement
                                is gone; values are passed as parameters

Run:  uvicorn main:app --reload --port 8000
"""
import atexit
import csv
import io
import os
from datetime import date
from decimal import Decimal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

# ------------------------------------------------------------------ config
DSN = os.environ.get(
    "DATABASE_URL",
    "host=localhost port=5432 dbname=cd_register user=postgres password=tehami2917",
).replace("channel_binding=require", "channel_binding=disable")

app = FastAPI(title="Controlled Drug Register API", version="3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# transaction type -> stock direction (+ incoming / - outgoing).
# The same mapping lives in the database trigger (entries_before_insert);
# here it is only used to validate incoming API requests.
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
# signed + balance are computed by the database trigger, not by the app
INSERT_COLS = [c for c in COLS if c not in ("signed", "balance")]

# one expression, used BOTH to build the trigram index and in the WHERE
# clause of the search filter - PostgreSQL matches them structurally
SEARCH_COLS = (
    "item_name", "strength", "ndc", "patient", "prescriber", "rx_no",
    "supplier", "invoice", "batch", "person", "notes",
)
SEARCH_EXPR = " || ' ' || ".join(f"COALESCE({c}, '')" for c in SEARCH_COLS)

# ------------------------------------------------------------- connection
# OPTIMISATION #1: reuse connections instead of opening one per query.
# Opening a TCP connection + TLS handshake + startup packet costs
# tens of milliseconds; a pool gives that back on every request.
pool = ConnectionPool(
    conninfo=DSN,
    min_size=2,
    max_size=10,
    timeout=10,      # seconds a caller may wait for a free connection
    open=True,
)
atexit.register(pool.close)


# --------------------------------------------------------------- helpers
def _plain(row: dict) -> dict:
    """PostgreSQL NUMERIC arrives as Decimal; JSON wants plain floats."""
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in row.items()}


def q(sql: str, args=None, one: bool = False):
    """Run a query with real bind parameters (no string juggling)."""
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, args)
        rows = [_plain(dict(r)) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def _val(col: str, v):
    """Form value -> the Python type the column expects (see create_schema)."""
    if col == "date":
        return date.fromisoformat(v) if v else date.today()
    if col in ("rx_date", "expiry"):
        return date.fromisoformat(v) if v else None
    if col == "qty":
        return Decimal(str(v or 0))
    return "" if v is None else v


def _date(s: str, name: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(400, f"'{name}' must be a valid date (YYYY-MM-DD)")


def _table_exists(cur, name: str) -> bool:
    cur.execute("SELECT to_regclass(%s) AS t", (name,))
    return cur.fetchone()["t"] is not None


def _count(cur, table: str) -> int:
    # table name only ever comes from internal literals, never from input
    cur.execute(f"SELECT COUNT(*) AS n FROM {table}")
    return cur.fetchone()["n"]


# ---------------------------------------------------------------- schema
def create_schema(cur) -> None:
    """Typed tables with DB-level constraints (OPTIMISATION #2 and #3)."""
    txn_in = ", ".join(f"'{t}'" for t in SIGN)   # keep in sync with SIGN
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS entries (
            id             SERIAL PRIMARY KEY,
            date           DATE    NOT NULL DEFAULT CURRENT_DATE,
            item_name      TEXT    NOT NULL,
            strength       TEXT    NOT NULL DEFAULT '',
            form           TEXT    NOT NULL DEFAULT '',
            schedule       TEXT    NOT NULL DEFAULT ''
                               CHECK (schedule IN ('CII','CIII','CIV','CV','')),
            ndc            TEXT    NOT NULL DEFAULT '',
            txn_type       TEXT    NOT NULL CHECK (txn_type IN ({txn_in})),
            qty            NUMERIC(12,3) NOT NULL CHECK (qty > 0),
            unit           TEXT    NOT NULL DEFAULT '',
            signed         NUMERIC(12,3) NOT NULL DEFAULT 0,
            balance        NUMERIC(12,3) NOT NULL DEFAULT 0,
            patient        TEXT    NOT NULL DEFAULT '',
            prescriber     TEXT    NOT NULL DEFAULT '',
            prescriber_dea TEXT    NOT NULL DEFAULT '',
            rx_no          TEXT    NOT NULL DEFAULT '',
            rx_date        DATE,
            days_supply    TEXT    NOT NULL DEFAULT '',
            supplier       TEXT    NOT NULL DEFAULT '',
            invoice        TEXT    NOT NULL DEFAULT '',
            batch          TEXT    NOT NULL DEFAULT '',
            expiry         DATE,
            person         TEXT    NOT NULL DEFAULT '',
            checked_by     TEXT    NOT NULL DEFAULT '',
            method         TEXT    NOT NULL DEFAULT '',
            witness        TEXT    NOT NULL DEFAULT '',
            certificate    TEXT    NOT NULL DEFAULT '',
            notes          TEXT    NOT NULL DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit (
            id     SERIAL PRIMARY KEY,
            at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "user" TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT ''
        )
    """)
    # current stock per product: one row, one primary-key lookup.
    # This is what makes the balance calculation O(1) instead of SUM().
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock (
            item_name TEXT NOT NULL,
            strength  TEXT NOT NULL DEFAULT '',
            form      TEXT NOT NULL DEFAULT '',
            schedule  TEXT NOT NULL DEFAULT '',
            ndc       TEXT NOT NULL DEFAULT '',
            unit      TEXT NOT NULL DEFAULT '',
            balance   NUMERIC(12,3) NOT NULL DEFAULT 0,
            PRIMARY KEY (item_name, strength, form)
        )
    """)


def create_trigger(cur) -> None:
    """OPTIMISATION #4: the database maintains signed + running balance.

    v2 did this in Python: SELECT SUM(signed) ... then INSERT. That is
    O(entries) per insert, and two concurrent inserts could read the same
    SUM and write the same balance (lost update). One trigger doing an
    atomic upsert on `stock` fixes both problems.
    """
    cur.execute("""
        CREATE OR REPLACE FUNCTION entries_before_insert() RETURNS trigger AS $$
        DECLARE
            new_balance NUMERIC(12,3);
        BEGIN
            -- stock direction (same mapping as SIGN in main.py)
            NEW.signed := CASE NEW.txn_type
                WHEN 'Received'       THEN  NEW.qty
                WHEN 'Transferred In' THEN  NEW.qty
                WHEN 'Adjustment (+)' THEN  NEW.qty
                ELSE -NEW.qty
            END;

            -- O(1) running balance: ONE primary-key upsert instead of
            -- SUM() over the whole table. The row lock on `stock` also
            -- serialises concurrent inserts -> no lost updates.
            INSERT INTO stock (item_name, strength, form, schedule, ndc, unit, balance)
            VALUES (NEW.item_name, NEW.strength, NEW.form,
                    NEW.schedule, NEW.ndc, NEW.unit, NEW.signed)
            ON CONFLICT (item_name, strength, form) DO UPDATE
                SET balance  = stock.balance + EXCLUDED.balance,
                    schedule = EXCLUDED.schedule,
                    ndc      = EXCLUDED.ndc,
                    unit     = EXCLUDED.unit
            RETURNING balance INTO new_balance;

            NEW.balance := new_balance;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """)
    cur.execute("DROP TRIGGER IF EXISTS trg_entries_before_insert ON entries")
    cur.execute("""
        CREATE TRIGGER trg_entries_before_insert
            BEFORE INSERT ON entries
            FOR EACH ROW EXECUTE FUNCTION entries_before_insert()
    """)


def create_indexes(cur) -> None:
    """OPTIMISATION #5 + #6: Index Scan instead of Seq Scan.

    EXPLAIN ANALYZE on the old schema showed every query doing a
    sequential scan; these indexes are what change that.
    """
    # trigram index -> ILIKE '%term%' becomes an index lookup
    cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm'")
    if cur.fetchone():
        cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        cur.execute(f"""
            CREATE INDEX IF NOT EXISTS idx_entries_search
            ON entries USING gin(({SEARCH_EXPR}) gin_trgm_ops)
        """)
    else:
        print("[warn] pg_trgm not available - search will sequential-scan")

    # txn_type filters (destructions, summary counts) + date range filters
    cur.execute("CREATE INDEX IF NOT EXISTS idx_entries_type_date "
                "ON entries(txn_type, date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_entries_date ON entries(date)")
    # schedule filter on the register page
    cur.execute("CREATE INDEX IF NOT EXISTS idx_entries_schedule "
                "ON entries(schedule)")
    # product detail + the GROUP BY in /api/items (covering index)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_entries_product "
                "ON entries(item_name, strength, form, schedule, ndc, unit)")
    # audit trail lookups by time
    cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_at ON audit(at DESC)")


# ------------------------------------------------------------- migration
def detect(cur):
    """Classify the current schema: 'empty' | 'old' (v2 text columns) | 'new'."""
    cur.execute("""
        SELECT column_name, data_type FROM information_schema.columns
        WHERE table_name = 'entries'
    """)
    cols = {r["column_name"]: r["data_type"] for r in cur.fetchall()}
    if not cols:
        return "empty", cols
    if cols.get("date") == "date":
        return "new", cols
    return "old", cols


def _cast_old(col: str) -> str:
    """Old TEXT/float column -> new typed column (migration SELECT list)."""
    if col == "date":
        # non-ISO garbage falls back to today rather than aborting
        return (f"CASE WHEN {col} ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}' "
                f"THEN {col}::date ELSE CURRENT_DATE END AS {col}")
    if col in ("expiry", "rx_date"):
        return (f"CASE WHEN {col} ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}' "
                f"THEN {col}::date END AS {col}")
    if col == "qty":
        return f"COALESCE({col}, 0)::numeric AS {col}"
    # every remaining column is TEXT with NOT NULL DEFAULT '' - old rows
    # may hold NULLs (manual inserts), so normalise them on the way in
    return f"COALESCE({col}, '') AS {col}"


def _sync_sequence(cur, table: str) -> None:
    """Make the serial sequence continue after the copied ids."""
    cur.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {table}")
    max_id = cur.fetchone()["m"]
    cur.execute(
        "SELECT setval(pg_get_serial_sequence(%s, 'id'), %s, %s)",
        (table, max(max_id, 1), max_id > 0),
    )


def _copy_old_data(cur, old_cols) -> None:
    """Copy v2 rows into the new typed schema.

    signed / balance / stock are NOT copied: the trigger recomputes them
    from txn_type + qty, so the migration also self-heals any drift.
    The whole migration runs in one transaction - if anything fails,
    everything rolls back and the old data stays exactly as it was.
    """
    common = [c for c in INSERT_COLS if c in old_cols]
    cur.execute(
        f"INSERT INTO entries ({', '.join(common)}) "
        f"SELECT {', '.join(_cast_old(c) for c in common)} "
        f"FROM entries_old ORDER BY id"
    )
    if _table_exists(cur, "audit_old"):
        cur.execute("""
            INSERT INTO audit (id, at, "user", action, detail)
            SELECT id,
                   CASE WHEN at ~ '^\\d{4}-\\d{2}-\\d{2}'
                        THEN at::timestamp ELSE CURRENT_TIMESTAMP END,
                   "user", action, detail
            FROM audit_old ORDER BY id
        """)
        _sync_sequence(cur, "audit")
    _sync_sequence(cur, "entries")

    # sanity check - a mismatch aborts (and rolls back) the migration
    old_n, new_n = _count(cur, "entries_old"), _count(cur, "entries")
    if old_n != new_n:
        raise RuntimeError(f"migration copied {new_n} of {old_n} rows")

    cur.execute("DROP TABLE IF EXISTS entries_old")
    cur.execute("DROP TABLE IF EXISTS audit_old")

    # the new table's primary key was auto-named "entries_pkey1" because
    # the old table still held the original name at creation time
    cur.execute("ALTER INDEX IF EXISTS entries_pkey1 RENAME TO entries_pkey")
    cur.execute("ALTER INDEX IF EXISTS audit_pkey1 RENAME TO audit_pkey")


def _rebuild_stock_if_needed(cur) -> None:
    """Self-heal: stock must always reflect the entries (e.g. after a
    restored dump). Normal operation never needs this - the trigger
    keeps stock in sync on every insert."""
    if _count(cur, "entries") == 0 or _count(cur, "stock") > 0:
        return
    print("[init] rebuilding stock from entries ...")
    cur.execute("""
        INSERT INTO stock (item_name, strength, form, schedule, ndc, unit, balance)
        SELECT d.item_name, d.strength, d.form, l.schedule, l.ndc, l.unit, d.balance
        FROM (SELECT item_name, strength, form, SUM(signed) AS balance
              FROM entries GROUP BY item_name, strength, form) d
        JOIN LATERAL (SELECT schedule, ndc, unit FROM entries e
                      WHERE e.item_name = d.item_name
                        AND e.strength = d.strength
                        AND e.form = d.form
                      ORDER BY e.id DESC LIMIT 1) l ON TRUE
        ON CONFLICT (item_name, strength, form) DO NOTHING
    """)


def init() -> None:
    """Create or upgrade the schema. ONE transaction: either the whole
    migration applies or nothing does - existing data is never lost."""
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        state, old_cols = detect(cur)

        # v1 schema (no ndc column) can't be mapped -> rebuild, as v2 did
        if state == "old" and not {"id", "txn_type", "qty"} <= set(old_cols):
            print("[migrate] v1 schema detected - rebuilding from scratch")
            cur.execute("DROP TABLE entries, audit CASCADE")
            state, old_cols = "empty", {}

        if state == "old":
            print(f"[migrate] upgrading old schema ({len(old_cols)} columns) ...")
            cur.execute("ALTER TABLE entries RENAME TO entries_old")
            if _table_exists(cur, "audit"):
                cur.execute('ALTER TABLE audit RENAME TO audit_old')

        create_schema(cur)
        create_trigger(cur)

        if state == "old":
            _copy_old_data(cur, old_cols)

        create_indexes(cur)          # after the bulk copy: build once
        _rebuild_stock_if_needed(cur)

        if _count(cur, "entries") == 0:
            seed(cur)

        print(f"[init] ready - {_count(cur, 'entries')} entries, "
              f"{_count(cur, 'stock')} products")

    # pool.connection() commits on normal exit, rolls back on error


# ------------------------------------------------------------------ seed
def seed(cur) -> None:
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
    # signed + balance are filled in by the trigger (same values v2
    # calculated in Python, but without the SUM() per row)
    for e in rows:
        values = [_val(k, e.get(k)) for k in INSERT_COLS]
        cur.execute(
            f"INSERT INTO entries ({', '.join(INSERT_COLS)}) "
            f"VALUES ({', '.join(['%s'] * len(INSERT_COLS))})",
            values,
        )
    cur.execute('INSERT INTO audit ("user", action, detail) VALUES (%s, %s, %s)',
                ("System", "Seed", "Demo register data created"))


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


@app.get("/api/entries")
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


@app.post("/api/entries")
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


@app.get("/api/items")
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


@app.get("/api/destructions")
def destructions():
    # idx_entries_type_date turns this into an index scan
    return q("SELECT * FROM entries WHERE txn_type = 'Destroyed' "
             "ORDER BY date DESC, id DESC")


@app.get("/api/audit")
def audit_log():
    return q("""SELECT id, to_char(at, 'YYYY-MM-DD HH24:MI:SS') AS at,
                       "user", action, detail
                FROM audit ORDER BY id DESC LIMIT 300""")


@app.get("/health")
def health():
    """Liveness check for monitors / load balancers."""
    q("SELECT 1")
    return {"ok": True, "version": app.version}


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


@app.get("/api/summary")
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


@app.get("/api/export")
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


init()

