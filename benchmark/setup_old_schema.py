"""
Rebuild the BENCHMARK database with the OLD (v2) schema + 100k rows.

This is the "before" state of the system, so the EXPLAIN ANALYZE and API
timings can be reproduced from scratch. The database it creates is
throwaway: cd_register_bench (the production db is never touched).

Run:  python setup_old_schema.py
"""
import time

import psycopg

ADMIN = "host=localhost port=5432 dbname=postgres user=postgres password=tehami2917"
BENCH = "host=localhost port=5432 dbname=cd_register_bench user=postgres password=tehami2917"

with psycopg.connect(ADMIN, autocommit=True) as c, c.cursor() as cur:
    cur.execute("DROP DATABASE IF EXISTS cd_register_bench")
    cur.execute("CREATE DATABASE cd_register_bench")
print("database cd_register_bench created")

with psycopg.connect(BENCH, autocommit=True) as c, c.cursor() as cur:
    # the OLD (v2) schema: every column TEXT, qty/signed/balance floats,
    # no indexes beyond the primary key - exactly what production had
    cur.execute("""CREATE TABLE entries (
        id SERIAL PRIMARY KEY,
        date TEXT, item_name TEXT, strength TEXT, form TEXT, schedule TEXT, ndc TEXT,
        txn_type TEXT, qty DOUBLE PRECISION, unit TEXT, signed DOUBLE PRECISION,
        balance DOUBLE PRECISION, patient TEXT, prescriber TEXT, prescriber_dea TEXT,
        rx_no TEXT, rx_date TEXT, days_supply TEXT, supplier TEXT, invoice TEXT,
        batch TEXT, expiry TEXT, person TEXT, checked_by TEXT, method TEXT,
        witness TEXT, certificate TEXT, notes TEXT)""")
    cur.execute("""CREATE TABLE audit (id SERIAL PRIMARY KEY, at TEXT,
        "user" TEXT, action TEXT, detail TEXT)""")

    t0 = time.perf_counter()
    cur.execute("""
        INSERT INTO entries (date, item_name, strength, form, schedule, ndc, txn_type,
            qty, unit, signed, balance, patient, prescriber, prescriber_dea, rx_no,
            rx_date, days_supply, supplier, invoice, batch, expiry, person, checked_by, notes)
        SELECT
            ('2026-01-01'::date + (g % 365))::text,
            (ARRAY['Morphine Sulphate','Diazepam','Tramadol','Oxycodone Solution',
                   'Alprazolam','Lorazepam','Codeine/APAP','Methadone',
                   'Fentanyl Transdermal','Hydrocodone/APAP'])[1 + g % 10],
            (ARRAY['5mg','10mg','50mg','2mg','0.5mg'])[1 + g % 5],
            'Tablet',
            (ARRAY['CII','CIII','CIV'])[1 + g % 3],
            '00406-5121-01',
            (ARRAY['Received','Supplied','Destroyed'])[1 + g % 3],
            1 + g % 100, 'tablet',
            CASE WHEN g % 3 = 0 THEN 10 ELSE -10 END, 0,
            CASE WHEN g % 3 = 1 THEN 'Patient ' || (g % 500) ELSE '' END,
            CASE WHEN g % 3 = 1 THEN 'Dr. ' || (g % 20) ELSE '' END,
            CASE WHEN g % 3 = 1 THEN 'DEA' || (g % 9999) ELSE '' END,
            CASE WHEN g % 3 = 1 THEN 'RX-' || g ELSE '' END,
            '', '30',
            CASE WHEN g % 3 = 0 THEN 'Supplier ' || (g % 7) ELSE '' END,
            CASE WHEN g % 3 = 0 THEN 'INV-' || g ELSE '' END,
            'BATCH' || (g % 100),
            CASE WHEN g % 5 = 0 THEN ('2027-01-01'::date + (g % 300))::text ELSE '' END,
            'Staff ' || (g % 10), 'Checker',
            CASE WHEN g % 3 = 2 THEN 'note, with comma "quoted"' ELSE 'demo row' END
        FROM generate_series(1, 100000) g""")
    print(f"100k entries inserted in {time.perf_counter() - t0:.1f}s")

    cur.execute("""INSERT INTO audit (at, "user", action, detail)
        SELECT ('2026-01-01'::date + (g % 300))::text || ' 09:00:00',
               'Staff ' || (g % 10), 'Received', 'audit row ' || g
        FROM generate_series(1, 500) g""")

    cur.execute("ANALYZE entries")
    cur.execute("ANALYZE audit")

    n = cur.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    print("entries rows:", n)
    cur.execute("""SELECT relname FROM pg_class
                   WHERE relkind = 'i' AND relnamespace = 'public'::regnamespace
                   ORDER BY relname""")
    print("indexes (old schema):", [r[0] for r in cur.fetchall()])
