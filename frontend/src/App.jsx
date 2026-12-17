import { useEffect, useState } from 'react'
import { get } from './api'
import EntryForm from './components/EntryForm'
import Products from './components/Products'
import Register from './components/Register'
import Reports from './components/Reports'

const TABS = ['Dashboard', 'Products', 'New Entry', 'Register', 'Stock & Reports', 'Audit Log']

export default function App() {
  const [tab, setTab] = useState('Dashboard')
  const [user, setUser] = useState('Kamran Ahmed')
  const [summary, setSummary] = useState(null)

  const load = () => get('/summary').then(setSummary).catch(() => {})
  useEffect(() => { load() }, [])

  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">CD</span>
          <div>
            <h1>Controlled Drug Register</h1>
            <small>Compliance &amp; Destruction Register</small>
          </div>
        </div>
        <div className="who">
          <label>Signed in as</label>
          <input value={user} onChange={(e) => setUser(e.target.value)} />
        </div>
      </header>

      <nav>
        {TABS.map((t) => (
          <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>

      <main>
        {tab === 'Dashboard' && <Dashboard s={summary} />}
        {tab === 'Products' && <Products />}
        {tab === 'New Entry' && <EntryForm user={user} onSaved={() => { load(); setTab('Register') }} />}
        {tab === 'Register' && <Register />}
        {tab === 'Stock & Reports' && <Reports />}
        {tab === 'Audit Log' && <Audit />}
      </main>

      <footer>Controlled Drug Register v3.0 — every entry is time-stamped and kept in the audit trail.</footer>
    </div>
  )
}

/* ------------------------------------------------------------ dashboard */
function Dashboard({ s }) {
  if (!s) return <p className="muted">Loading…</p>
  const cards = [
    ['Total Entries', s.total_entries],
    ['Items Tracked', s.items_tracked],
    ['Supplied Today', s.supplied_today],
    ['Destroyed (total)', s.destroyed_total],
  ]
  return (
    <section>
      <div className="cards">
        {cards.map(([label, value]) => (
          <div className="card" key={label}>
            <span>{label}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>

      <h2>Alerts</h2>
      {s.alerts.length === 0 && <p className="muted">No alerts — stock and expiry are healthy.</p>}
      <ul className="alerts">
        {s.alerts.map((a, i) => (
          <li key={i} className={a.level}>{a.text}</li>
        ))}
      </ul>

      <h2>Recent Activity</h2>
      <table>
        <thead>
          <tr><th>Date</th><th>Item</th><th>Type</th><th>Qty</th><th>Balance</th><th>By</th></tr>
        </thead>
        <tbody>
          {s.recent.map((r) => (
            <tr key={r.id}>
              <td>{r.date}</td>
              <td>{r.item_name} {r.strength}</td>
              <td><span className={'pill ' + r.txn_type.toLowerCase()}>{r.txn_type}</span></td>
              <td>{r.qty} {r.unit}</td>
              <td>{r.balance}</td>
              <td>{r.person}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

/* ------------------------------------------------------------ audit log */
function Audit() {
  const [rows, setRows] = useState([])
  useEffect(() => { get('/audit').then(setRows) }, [])
  return (
    <section>
      <h2>Audit Trail</h2>
      <p className="muted">Immutable log of every action performed in the register.</p>
      <table>
        <thead><tr><th>Timestamp</th><th>User</th><th>Action</th><th>Detail</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.at}</td>
              <td>{r.user}</td>
              <td><span className="pill">{r.action}</span></td>
              <td>{r.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
