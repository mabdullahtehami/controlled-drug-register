# Controlled Drug Register (CDR)

A pharmacy **Controlled Drug Register** in USA style (DEA schedules CII–CV) with NDC, prescriber DEA
number, prescription details, running stock balance, destruction log and a full audit trail.

## Project structure

```
control-drug-register/
├── backend/                Python (FastAPI + PostgreSQL)
│   ├── main.py             All API endpoints + database
│   └── requirements.txt
└── frontend/               React (Vite)
    ├── index.html
    ├── vite.config.js      /api calls proxied to backend :8000
    └── src/
        ├── App.jsx         Layout, tabs, dashboard, audit log
        ├── api.js          Small fetch helper
        ├── styles.css
        └── components/
            ├── EntryForm.jsx   New register entry (with compliance checks)
            ├── Register.jsx    Full register with search / filters / export
            └── Reports.jsx     Stock on hand + destruction register
```

## Run locally

**1. Backend** (needs PostgreSQL running, database `cd_register`, user `postgres`):

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

**2. Frontend** (second terminal):

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** — the Vite dev server forwards `/api` to the backend.

## Features

| Tab | What it does |
|---|---|
| Dashboard | Totals, low-stock & expiry alerts, recent activity |
| New Entry | Received / Supplied / Destroyed / Transferred / Adjustment with compliance checks |
| Register | Every line with Qty In, Qty Out, running balance, search, type/schedule/date filters, CSV export, print |
| Stock & Reports | Current balance per drug (NDC, expiry status) + destruction register |
| Audit Log | Immutable time-stamped log of every action |

**Standard register points covered:** drug name, strength, form, DEA schedule, NDC, transaction type,
quantity in/out, running balance, patient, prescriber + DEA number, prescription no. & date,
days supply, supplier & invoice, lot/batch, expiry, recorded-by, checked-by (2nd check),
destruction method/witness/certificate, notes, audit trail.

Register entries can **not** be deleted (as required for controlled drug records) — corrections are
made with an *Adjustment* entry, and every action is written to the audit log.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/entries` | All register lines (newest first) |
| POST | `/api/entries` | Add entry (validates compliance rules) |
| GET | `/api/items` | Stock on hand with expiry status |
| GET | `/api/destructions` | Destruction register |
| GET | `/api/summary` | Dashboard totals + alerts |
| GET | `/api/audit` | Audit trail |
| GET | `/api/export?view=entries\|items\|destructions` | CSV download |
