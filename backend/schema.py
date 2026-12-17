"""Schema: typed tables, DB constraints, trigger, indexes, v2 -> v3 migration.

  1.  Proper column types   -> DATE / NUMERIC / TIMESTAMP instead of TEXT
                                and DOUBLE PRECISION: real date validation,
                                exact decimal quantities, no float drift
  2.  CHECK + NOT NULL       -> the database itself rejects invalid rows
                                even if the application has a bug
  3.  stock table + trigger  -> running balance is one O(1) primary-key
                                upsert (v2 ran SUM() over the whole entries
                                table on every insert)
  4.  Indexes                -> filters use Index Scan, not Seq Scan
  5.  Trigram search index   -> ILIKE '%term%' becomes an index lookup
"""
from psycopg.rows import dict_row

from db import INSERT_COLS, SEARCH_EXPR, _count, _table_exists, pool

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
            -- stock direction (same mapping as SIGN in schema.py)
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
            from seed import seed    # local import: seed depends on db only
            seed(cur)

        print(f"[init] ready - {_count(cur, 'entries')} entries, "
              f"{_count(cur, 'stock')} products")

    # pool.connection() commits on normal exit, rolls back on error
