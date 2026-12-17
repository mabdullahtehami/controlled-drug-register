import { useEffect, useState } from 'react'
import { get, download } from '../api'
import { TYPES } from './EntryForm'

const SCHEDULES = ['CII', 'CIII', 'CIV', 'CV']
const PAGE_SIZE = 100
const pillClass = (r) => (r.txn_type === 'Destroyed' ? 'bad' : r.signed > 0 ? 'in' : 'out')

// All filtering + pagination now happens on the SERVER (indexed SQL
// queries). v2 downloaded the whole table and filtered it here with
// JavaScript - that does not scale past a few thousand rows.
export default function Register() {
  const [f, setF] = useState({ search: '', type: '', sch: '', from: '', to: '', page: 0 })
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)

  // page always resets to 0 when a filter changes
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value, page: 0 })

  useEffect(() => {
    const t = setTimeout(() => {
      const p = new URLSearchParams()
      if (f.search) p.set('search', f.search)
      if (f.type) p.set('txn_type', f.type)
      if (f.sch) p.set('schedule', f.sch)
      if (f.from) p.set('from_date', f.from)
      if (f.to) p.set('to_date', f.to)
      p.set('limit', PAGE_SIZE)
      p.set('offset', f.page * PAGE_SIZE)
      get('/entries?' + p.toString())
        .then((d) => { setRows(d.items); setTotal(d.total) })
        .catch(() => {})
    }, 250) // debounce: one request per pause in typing, not per keystroke
    return () => clearTimeout(t)
  }, [f])

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <section>
      <div className="toolbar">
        <input
          placeholder="Search drug, patient, Rx no, invoice…"
          value={f.search}
          onChange={set('search')}
        />
        <select value={f.type} onChange={set('type')}>
          <option value="">All transaction types</option>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
        <select value={f.sch} onChange={set('sch')}>
          <option value="">All schedules</option>
          {SCHEDULES.map((s) => <option key={s}>{s}</option>)}
        </select>
        <input type="date" value={f.from} onChange={set('from')} title="From date" />
        <input type="date" value={f.to} onChange={set('to')} title="To date" />
        <span className="spacer" />
        <button onClick={() => download('/export?view=entries', 'cd_register.csv')}>⬇ Export CSV</button>
        <button onClick={() => window.print()}>🖨 Print</button>
      </div>

      <div className="toolbar">
        <span className="muted">
          {rows.length} of {total} entries · page {f.page + 1} of {pages}
        </span>
        <span className="spacer" />
        <button disabled={f.page === 0} onClick={() => setF({ ...f, page: f.page - 1 })}>
          ‹ Prev
        </button>
        <button disabled={f.page + 1 >= pages} onClick={() => setF({ ...f, page: f.page + 1 })}>
          Next ›
        </button>
      </div>

      <table>
        <thead>
          <tr>
            <th>#</th><th>Date</th><th>Drug</th><th>Sch</th><th>Type</th>
            <th>Qty In</th><th>Qty Out</th><th>Balance</th><th>Patient / Rx</th>
            <th>Supplier / Inv.</th><th>Recorded by</th><th>Checked</th><th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id}>
              <td>{total - f.page * PAGE_SIZE - i}</td>
              <td>{r.date}</td>
              <td>
                <b>{r.item_name}</b> {r.strength}
                <small>{r.form} · NDC {r.ndc || '—'} · Exp {r.expiry || '—'}</small>
              </td>
              <td>{r.schedule}</td>
              <td><span className={'pill ' + pillClass(r)}>{r.txn_type}</span></td>
              <td className="qty-in">{r.signed > 0 ? `${r.qty} ${r.unit}` : '—'}</td>
              <td className="qty-out">{r.signed < 0 ? `${r.qty} ${r.unit}` : '—'}</td>
              <td><b>{r.balance}</b></td>
              <td>
                {r.patient || '—'}
                <small>{r.rx_no ? `Rx ${r.rx_no} · ${r.prescriber} · DEA ${r.prescriber_dea || '—'}` : ''}</small>
              </td>
              <td>
                {r.supplier || '—'}
                <small>{r.invoice || ''}</small>
              </td>
              <td>{r.person}</td>
              <td>{r.checked_by}</td>
              <td className="notes">
                {r.method ? `${r.method} · Witness: ${r.witness} · Cert: ${r.certificate}` : ''}
                {r.notes}
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr><td colSpan="13" className="muted">No entries found.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
