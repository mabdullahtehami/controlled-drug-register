import { useEffect, useState } from 'react'
import { get, download } from '../api'

export default function Reports() {
  const [items, setItems] = useState([])
  const [dest, setDest] = useState([])

  useEffect(() => {
    get('/items').then(setItems)
    get('/destructions').then(setDest)
  }, [])

  return (
    <section>
      <div className="toolbar">
        <h2>Stock on Hand</h2>
        <span className="spacer" />
        <button onClick={() => download('/export?view=items', 'cd_stock.csv')}>⬇ Stock CSV</button>
        <button onClick={() => download('/export?view=destructions', 'cd_destructions.csv')}>⬇ Destruction CSV</button>
        <button onClick={() => window.print()}>🖨 Print</button>
      </div>

      <table>
        <thead>
          <tr>
            <th>Drug</th><th>Sch</th><th>NDC</th><th>Unit</th><th>Balance</th>
            <th>Expiry</th><th>Last movement</th><th>Status</th>
          </tr>
        </thead>
        <tbody>
          {items.map((r, i) => (
            <tr key={i}>
              <td><b>{r.item_name}</b> {r.strength}<small>{r.form}</small></td>
              <td>{r.schedule}</td>
              <td>{r.ndc || '—'}</td>
              <td>{r.unit}</td>
              <td><b>{r.balance}</b></td>
              <td>{r.expiry || '—'}{r.expiry_days !== null && <small>{r.expiry_days} days left</small>}</td>
              <td>{r.last_move}</td>
              <td>
                <span className={'status ' + r.status.toLowerCase().replace(' ', '-')}>{r.status}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Destruction Register</h2>
      <p className="muted">Every destroyed quantity with method, witness and certificate number.</p>
      <table>
        <thead>
          <tr>
            <th>Date</th><th>Drug</th><th>Qty</th><th>Method</th>
            <th>Witness</th><th>Certificate</th><th>Authorised by</th><th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {dest.map((r) => (
            <tr key={r.id}>
              <td>{r.date}</td>
              <td><b>{r.item_name}</b> {r.strength}</td>
              <td>{r.qty} {r.unit}</td>
              <td>{r.method}</td>
              <td>{r.witness}</td>
              <td>{r.certificate}</td>
              <td>{r.person}</td>
              <td>{r.notes}</td>
            </tr>
          ))}
          {dest.length === 0 && <tr><td colSpan="8" className="muted">No destructions recorded.</td></tr>}
        </tbody>
      </table>
    </section>
  )
}
