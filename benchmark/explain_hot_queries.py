"""EXPLAIN ANALYZE the four hot queries of the CD register.

Run it against BOTH schemas to compare:

    python setup_old_schema.py                       # rebuild old schema
    python explain_hot_queries.py BEFORE old         # old schema, no indexes
    ... start new code on the bench db (auto-migrates) ...
    python explain_hot_queries.py AFTER new          # new schema, indexed

The plan summary (scan type + execution time) is printed and appended to
explain_results.txt so both runs can be pasted side by side.
"""
import sys

import psycopg
from psycopg.rows import dict_row

LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
WHICH = sys.argv[2] if len(sys.argv) > 2 else "old"   # old | new

DB = "cd_register_bench" if WHICH == "old" else "cd_register_bench"
DSN = f"host=localhost port=5432 dbname={DB} user=postgres password=tehami2917"

# The v2 code ran these as raw queries (no indexes existed), so the same
# SQL is used against both schemas - only the schema/indexes differ.
QUERIES = [
    ("register filter (txn_type)",
     "SELECT * FROM entries WHERE txn_type='Destroyed' ORDER BY date DESC, id DESC"),
    ("item balance (per INSERT in v2)",
     "SELECT COALESCE(SUM(signed),0) s FROM entries WHERE item_name='Morphine Sulphate' "
     "AND strength='10mg' AND form='Tablet'"),
    ("supplied today (dashboard)",
     "SELECT COALESCE(SUM(qty),0) n FROM entries WHERE txn_type='Supplied' AND date='2026-06-15'"),
    ("product catalog (GROUP BY)",
     "SELECT item_name, strength, form, schedule, ndc, unit, SUM(signed) balance, "
     "MAX(expiry) expiry FROM entries GROUP BY item_name, strength, form, schedule, ndc, unit"),
]

out = [f"\n########## EXPLAIN ANALYZE - {LABEL} ##########"]
with psycopg.connect(DSN) as conn, conn.cursor(row_factory=dict_row) as cur:
    for name, sql in QUERIES:
        cur.execute("EXPLAIN ANALYZE " + sql)
        plan = [list(r.values())[0] for r in cur.fetchall()]
        exec_line = [l for l in plan if l.strip().startswith("Execution Time")]
        scan = [l.strip() for l in plan if "Scan" in l][0]
        out.append(f"\n--- {name} ---")
        out.append(f"    {scan}")
        out.append(f"    {exec_line[0].strip()}")

text = "\n".join(out)
print(text)

with open("explain_results.txt", "a") as f:
    f.write(text + "\n")
