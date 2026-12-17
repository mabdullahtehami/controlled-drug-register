import { useEffect, useState } from 'react'
import { get } from '../api'

const pillClass = (r) => (r.txn_type === 'Destroyed' ? 'bad' : r.signed > 0 ? 'in' : 'out')

export default function Products() {
  const [drugs, setDrugs] = useState([])
  const [sel, setSel] = useState(null)      // the product card that is open
  const [history, setHistory] = useState(null) // its entries, fetched on demand
  const [find, setFind] = useState('')

  // Only the catalog is loaded here. v2 also downloaded EVERY register
  // entry on this page just so it could filter them after a click -
  // now the entries are fetched from the server for that one drug only.
  useEffect(() => { get('/items').then(setDrugs) }, [])

  const open = (d) => {
    const p = new URLSearchParams({
      item_name: d.item_name, strength: d.strength, form: d.form, limit: 500,
    })
    setSel(d)
    setHistory(null)
    get('/entries?' + p.toString())
      .then((r) => setHistory(r.items))
      .catch(() => setHistory([]))
  }

  const list = drugs.filter((d) => JSON.stringify(d).toLowerCase().includes(find.toLowerCase()))

  if (sel) {
    if (history === null) {
      return (
        <section>
          <div className="detail-head">
            <button onClick={() => { setSel(null); setHistory(null) }}>← All drugs</button>
            <div className="grow"><h2>{sel.item_name} {sel.strength}</h2></div>
          </div>
          <p className="muted">Loading register history…</p>
        </section>
      )
    }
    return <Detail d={sel} rows={history} onBack={() => { setSel(null); setHistory(null) }} />
  }

  return (
    <section>
      <div className="toolbar">
        <h2>Controlled Drug Products</h2>
        <input placeholder="Search drug, NDC, schedule…" value={find} onChange={(e) => setFind(e.target.value)} />
        <span className="spacer" />
        <span className="muted">{list.length} of {drugs.length} products</span>
      </div>
      <p className="muted">Complete list of controlled drugs — click any drug to open its full register details.</p>

      <div className="products">
        {list.map((d) => (
          <div className="drug-card" key={d.item_name + d.strength + d.form} onClick={() => open(d)}>
            <div className="drug-top">
              <h3>{d.item_name}</h3>
              <span className={'sched ' + d.schedule.toLowerCase()}>{d.schedule}</span>
            </div>
            <div className="drug-sub">{d.strength} · {d.form}</div>
            <div className="drug-meta">
              <span>NDC {d.ndc || '—'}</span>
              <span>{d.entries} entries</span>
            </div>
            <div className="drug-foot">
              <strong>{d.balance} {d.unit}</strong>
              <span className={'status ' + d.status.toLowerCase().replace(' ', '-')}>{d.status}</span>
            </div>
            <div className="muted drug-exp">Exp {d.expiry || '—'} · Last move {d.last_move}</div>
          </div>
        ))}
        {list.length === 0 && <p className="muted">No drug found.</p>}
      </div>
    </section>
  )
}

/* ------------------------------------------------------ drug detail view */
function Detail({ d, rows, onBack }) {
  // balances grouped by batch (for the batch table)
  const batches = Object.values(
    rows.filter((r) => r.batch).reduce((m, r) => {
      const k = r.batch + '|' + r.expiry
      m[k] = m[k] || { batch: r.batch, expiry: r.expiry, balance: 0, last: '' }
      m[k].balance += r.signed
      if (r.date > m[k].last) m[k].last = r.date
      return m
    }, {}),
  )

  const stats = [
    ['Current stock', `${d.balance} ${d.unit}`],
    ['Total received', d.qty_in],
    ['Total issued', d.qty_out],
    ['Supplied to patients', d.supplied],
    ['Destroyed', d.destroyed],
    ['Expiry', d.expiry || '—'],
  ]

  return (
    <section>
      <div className="detail-head">
        <button onClick={onBack}>← All drugs</button>
        <div className="grow">
          <h2>{d.item_name} {d.strength}</h2>
          <div className="muted">{d.form} · NDC {d.ndc || '—'} · {d.entries} register entries</div>
        </div>
        <span className={'sched lg ' + d.schedule.toLowerCase()}>{d.schedule}</span>
      </div>

      <div className="stat-grid">
        {stats.map(([label, value]) => (
          <div className="stat" key={label}>
            <span>{label}</span>
            <b>{value}</b>
          </div>
        ))}
      </div>

      <h3>Batches on file</h3>
      <table>
        <thead>
          <tr><th>Batch / lot</th><th>Expiry</th><th>Balance</th><th>Last movement</th></tr>
        </thead>
        <tbody>
          {batches.map((b, i) => (
            <tr key={i}>
              <td><b>{b.batch}</b></td>
              <td>{b.expiry || '—'}</td>
              <td><b>{b.balance}</b></td>
              <td>{b.last}</td>
            </tr>
          ))}
          {batches.length === 0 && <tr><td colSpan="4" className="muted">No batch recorded.</td></tr>}
        </tbody>
      </table>

      <h3>Complete register history</h3>
      <table>
        <thead>
          <tr>
            <th>Date</th><th>Type</th><th>Qty In</th><th>Qty Out</th><th>Balance</th>
            <th>Patient / Rx</th><th>Supplier / Inv.</th><th>Recorded by</th><th>Checked</th><th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.date}</td>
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
                {r.batch ? `Lot ${r.batch} · Exp ${r.expiry}` : ''}
                {r.notes}
              </td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan="10" className="muted">No entries.</td></tr>}
        </tbody>
      </table>

      <div className="actions">
        <button onClick={window.print}>🖨 Print this drug</button>
      </div>
    </section>
  )
}
