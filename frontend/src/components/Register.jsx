import { useEffect, useState } from 'react'
import { get, download } from '../api'
import { TYPES } from './EntryForm'

const SCHEDULES = ['CII', 'CIII', 'CIV', 'CV']
const pillClass = (r) => (r.txn_type === 'Destroyed' ? 'bad' : r.signed > 0 ? 'in' : 'out')

export default function Register() {
  const [rows, setRows] = useState([])
  const [search, setSearch] = useState('')
  const [type, setType] = useState('')
  const [sch, setSch] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')

  useEffect(() => { get('/entries').then(setRows) }, [])

  const view = rows.filter(
    (r) =>
      (!type || r.txn_type === type) &&
      (!sch || r.schedule === sch) &&
      (!from || r.date >= from) &&
      (!to || r.date <= to) &&
      (!search || JSON.stringify(r).toLowerCase().includes(search.toLowerCase())),
  )

  return (
    <section>
      <div className="toolbar">
        <input
          placeholder="Search drug, patient, Rx no, invoice…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All transaction types</option>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
        <select value={sch} onChange={(e) => setSch(e.target.value)}>
          <option value="">All schedules</option>
          {SCHEDULES.map((s) => <option key={s}>{s}</option>)}
        </select>
        <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} title="From date" />
        <input type="date" value={to} onChange={(e) => setTo(e.target.value)} title="To date" />
        <span className="spacer" />
        <button onClick={() => download('/export?view=entries', 'cd_register.csv')}>⬇ Export CSV</button>
        <button onClick={() => window.print()}>🖨 Print</button>
      </div>

      <p className="muted">{view.length} of {rows.length} entries</p>

      <table>
        <thead>
          <tr>
            <th>#</th><th>Date</th><th>Drug</th><th>Sch</th><th>Type</th>
            <th>Qty In</th><th>Qty Out</th><th>Balance</th><th>Patient / Rx</th>
            <th>Supplier / Inv.</th><th>Recorded by</th><th>Checked</th><th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {view.map((r, i) => (
            <tr key={r.id}>
              <td>{view.length - i}</td>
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
          {view.length === 0 && (
            <tr><td colSpan="13" className="muted">No entries found.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
