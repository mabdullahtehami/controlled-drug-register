"""
Controlled Drug (CD) Register - USA style backend (PostgreSQL)

v3.0 - database-optimised rewrite. What changed and why:

  1.  Connection pool        -> connections are reused (v2 opened a brand
                                new connection for EVERY single query)
  2.  Proper column types   -> DATE / NUMERIC / TIMESTAMP instead of TEXT
  3.  CHECK + NOT NULL       -> the database rejects invalid rows itself
  4.  stock table + trigger  -> O(1) balance upsert instead of SUM()
  5.  Indexes + trigram      -> filters use Index Scan, not Seq Scan
  6.  Pagination + filters   -> /api/entries returns one page, not the table
  7.  Single summary query   -> dashboard is one round-trip (v2: five)
  8.  Server-side CSV cursor -> exports stream in constant memory
  9.  Real parameters        -> real bind parameters, no string juggling

Code layout:
  db.py      connection pool, query helpers, column lists
  schema.py  tables, trigger, indexes, v2 -> v3 migration
  seed.py    demo data
  routes.py  API endpoints
  main.py    app entry point (this file)

Run:  uvicorn main:app --reload --port 8000
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes import VERSION, router
from schema import init

app = FastAPI(title="Controlled Drug Register API", version=VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)

init()          # create / migrate the schema, seed demo data if empty
