"""Shared database layer: connection pool, query helpers, column lists."""
import atexit
import os
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DSN = os.environ.get(
    "DATABASE_URL",
    "host=localhost port=5432 dbname=cd_register user=postgres password=tehami2917",
).replace("channel_binding=require", "channel_binding=disable")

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
